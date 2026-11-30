"""In-turn provenance for provider-bound tool results; never serialized to providers."""
from copy import deepcopy

from .base import DriverError, authorize_protected_results


class ToolResultProvenance:
    def __init__(self, policy):
        self.policy = policy
        self._records = {}

    def record(self, block, tool, result):
        if self.policy is not None:
            self._records[id(block)] = (block, deepcopy(block), tool.name,
                                         len(result) == 3, result[2] if len(result) == 3 else None)

    async def check(self, rows, user, chat):
        if self.policy is None:
            return
        protected = []
        for row in rows:
            if not isinstance(row, dict):
                raise DriverError("access_lost")
            blocks = [row]
            if isinstance(row.get("content"), list):
                blocks.extend(row["content"])
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                if (block.get("role") != "tool" and
                        block.get("type") not in {"tool_result", "function_call_output"}):
                    continue
                record = self._records.get(id(block))
                if record is None or record[0] is not block or record[1] != block:
                    raise DriverError("access_lost")
                if record[3]:
                    protected.append((record[2], record[4]))
        await authorize_protected_results(self.policy, user, chat, protected)
