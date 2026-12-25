"""Owner-only REST API for catalogue, persistent chats, and turns."""
import uuid
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from django_core_micha.ai_policy import app_config

from . import dictation_setting, model_choice
from .hooks import can_access_scope
from .access import can_view_chat
from .models import AssistantChat
from .history import summary_payload
from .pagination import InvalidCursor, decode_cursor, encode_cursor
from .turns import delete_session, reconcile_interrupted, turn_payload

SELECTION_ERRORS = ("model_not_released", "invalid_selection")

def _chat(user, chat_id):
    try: chat = AssistantChat.objects.get(pk=chat_id)
    except (AssistantChat.DoesNotExist, ValueError): raise Http404
    if not can_view_chat(user, chat): raise Http404
    reconcile_interrupted(chat)
    return chat

def _iso(value): return value.isoformat() if value else None
def payload(chat):
    return {"id":str(chat.pk),"scope":chat.scope,"title":chat.title,"title_source":chat.title_source,
        "archived_at":_iso(chat.archived_at),"driver":chat.selected_driver,"model":chat.selected_model,
        "effort":chat.selected_effort,"created_at":_iso(chat.created_at),"updated_at":_iso(chat.updated_at)}

def _problem(code, status_code=400): return Response({"code":code,"error":code},status=status_code)

def _cursor_context(kind,user,**extra): return {"kind":kind,"user":str(user.pk),**extra}

def _no_store(response):
    response["Cache-Control"]="no-store"; return response

def _selection_values(body, chat=None):
    """The ``model`` and ``effort`` of a create/patch body as ``(model, effort)``, or ``None`` for a malformed body."""
    if any(key in body and not isinstance(body[key], str) for key in ("model", "effort")):
        return None
    model = body.get("model", chat.selected_model if chat else "")
    if "effort" in body:
        effort = body["effort"]
    else:
        effort = chat.selected_effort if chat and model == chat.selected_model else None
    return model or None, effort

def _entry(item, default_model):
    return {"id": item["id"], "model": item["id"], "family": item["family"], "provider": item["provider"],
            "tier": item["tier"], "efforts": item["efforts"], "default_effort": item["default_effort"],
            "default": item["id"] == default_model, "route": item["route"]}

class CatalogueView(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request):
        offered=model_choice.released_models(request.user)
        default=model_choice.default_selection(request.user,offered)
        entries=[_entry(item,default["model"] if default else None) for item in offered]
        return _no_store(Response({"default":default,"entries":entries}))

class AvailabilityView(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request):
        if "scope" in request.query_params:
            if not can_access_scope(request.user,request.query_params.get("scope","")): return _problem("not_found",404)
        if not app_config.served(): return self._answer("unavailable","not_served")
        if not model_choice.released_models(request.user): return self._answer("unavailable","no_model_enabled")
        return self._answer("available",None)
    @staticmethod
    def _answer(state,reason):
        body={"status":state,"reason":reason}
        dictation=dictation_setting.status_payload()  # absent unless the app switched dictation on
        if dictation is not None: body["dictation"]=dictation
        return Response(body)

class ChatListCreateView(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request):
        archived=request.query_params.get("archived","false").lower() in {"1","true","yes"}
        try: limit=min(100,max(1,int(request.query_params.get("limit",20))))
        except (TypeError,ValueError): return _problem("invalid_cursor")
        scope=request.query_params.get("scope")
        if scope is not None and not can_access_scope(request.user,scope): return _problem("not_found",404)
        context=_cursor_context("chats",request.user,archived=archived,limit=limit,scope=scope)
        qs=AssistantChat.objects.filter(owner=request.user,archived_at__isnull=not archived)
        if scope is not None:
            qs=qs.filter(scope=scope)
        if request.query_params.get("cursor"):
            try:
                c=decode_cursor(request.query_params["cursor"],context); stamp=timezone.datetime.fromisoformat(c["updated_at"]); cid=uuid.UUID(c["id"])
                qs=qs.filter(Q(updated_at__lt=stamp)|Q(updated_at=stamp,pk__lt=cid))
            except Exception: return _problem("invalid_cursor")
        rows=[row for row in qs.order_by("-updated_at","-pk") if can_view_chat(request.user,row)][:limit+1]
        more=len(rows)>limit; rows=rows[:limit]
        nxt=encode_cursor({"updated_at":rows[-1].updated_at.isoformat(),"id":str(rows[-1].pk)},context) if more and rows else None
        return Response({"results":[payload(x) for x in rows],"next":nxt,"has_more":more})
    def post(self,request):
        body=request.data if isinstance(request.data,dict) else {}
        if set(body)-{"title","scope","model","effort"}: return _problem("invalid_request")
        scope=body.get("scope","")
        if not isinstance(scope,str) or len(scope)>255 or not can_access_scope(request.user,scope): return _problem("access_lost",403)
        values=_selection_values({key:value for key,value in body.items() if key in ("model","effort")})
        if values is None: return _problem("invalid_request")
        model,effort=values
        selected={}
        draft=AssistantChat(owner=request.user,scope=scope)  # the route rule of a chat applies before it is stored
        if model is None:
            default=model_choice.default_selection(request.user,chat=draft)
            if default:
                model=default["model"]
                effort=effort if "effort" in body else default["effort"]
            elif effort is not None:
                return _problem("invalid_selection")
        if model:
            try: resolved=model_choice.validate_selection(request.user,model,effort,chat=draft)
            except ValueError as exc: return _problem(str(exc) if str(exc) in SELECTION_ERRORS else "invalid_selection")
            selected=dict(selected_driver=resolved.driver,selected_model=resolved.model,selected_effort=resolved.effort,
                selected_source_id=resolved.source_id,selected_provider=resolved.provider,selected_family=resolved.family)
        title=body.get("title","New chat")
        if not isinstance(title,str) or not title.strip() or len(title)>200: return _problem("invalid_title")
        chat=AssistantChat.objects.create(owner=request.user,scope=scope,title=title.strip(),
            title_source="user" if "title" in body else "automatic",**selected)
        return Response(payload(chat),status=status.HTTP_201_CREATED)

class ChatDetailView(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request,chat_id): return Response(payload(_chat(request.user,chat_id)))
    @transaction.atomic
    def patch(self,request,chat_id):
        # Row lock: archiving serializes with a concurrent group-grant save on the same chat.
        chat = AssistantChat.objects.select_for_update().filter(pk=chat_id).first()
        if chat is None or not can_view_chat(request.user, chat): raise Http404
        reconcile_interrupted(chat)
        body=request.data if isinstance(request.data,dict) else {}
        if chat.archived_at and body.get("archived") is not False: return _problem("archived",409)
        if not body or set(body)-{"title","archived","model","effort"}: return _problem("invalid_request")
        if "title" in body:
            title=body["title"]
            if not isinstance(title,str) or not title.strip() or len(title)>200: return _problem("invalid_title")
            chat.title=title.strip(); chat.title_source="user"
        if "archived" in body:
            if type(body["archived"]) is not bool: return _problem("invalid_request")
            chat.archived_at=timezone.now() if body["archived"] else None
        if set(body)&{"model","effort"}:
            values=_selection_values(body,chat)
            if values is None: return _problem("invalid_request")
            try: resolved=model_choice.validate_selection(request.user,*values,chat=chat)
            except ValueError as exc: return _problem(str(exc) if str(exc) in SELECTION_ERRORS else "invalid_selection")
            chat.selected_driver,chat.selected_model,chat.selected_effort=resolved.driver,resolved.model,resolved.effort
            chat.selected_source_id,chat.selected_provider,chat.selected_family=resolved.source_id,resolved.provider,resolved.family
        chat.save(); return Response(payload(chat))
    def delete(self,request,chat_id):
        chat=_chat(request.user,chat_id)  # a chat of another user is a 404 already
        delete_session(chat); chat.delete(); return Response(status=204)

class TurnsView(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request,chat_id):
        chat=_chat(request.user,chat_id)
        try: limit=min(100,max(1,int(request.query_params.get("limit",50))))
        except (TypeError,ValueError): return _problem("invalid_cursor")
        context=_cursor_context("turns",request.user,chat=str(chat.pk),limit=limit)
        qs=chat.turns.all()
        if request.query_params.get("cursor"):
            try:
                c=decode_cursor(request.query_params["cursor"],context); seq=int(c["sequence"]); qs=qs.filter(sequence__lt=seq)
            except Exception: return _problem("invalid_cursor")
        rows=list(qs.order_by("-sequence")[:limit+1]); more=len(rows)>limit; rows=rows[:limit]; rows.reverse()
        nxt=encode_cursor({"sequence":rows[0].sequence},context) if more and rows else None
        result={"results":[turn_payload(row,chat,viewer=request.user) for row in rows],"next":nxt,"has_more":more}
        if not request.query_params.get("cursor"):
            result["summary"]=summary_payload(chat)
        response = Response(result)
        if any(row.protected_replay is not None for row in rows):
            response["Cache-Control"] = "private, no-store"
        return response
