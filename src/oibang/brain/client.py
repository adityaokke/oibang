"""Claude via the Agent SDK: one long-lived session, only Oibang's own tools."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from datetime import timedelta

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    StreamEvent,
    TextBlock,
    ToolUseBlock,
)

from ..clock import Clock
from ..config import AppConfig
from ..tasks.repository import Repository
from .confirm import ConfirmationStore

log = logging.getLogger(__name__)

KEYRING_SERVICE = "oibang"
KEYRING_USER = "anthropic_api_key"


class BrainError(RuntimeError):
    pass


def resolve_auth_env(auth: str) -> dict[str, str]:
    """Pick the credential the Claude Code CLI subprocess will use.

    subscription: drop any API key from our own environment, so the CLI falls back
                  to the Claude Code login on this machine (an API key would win).
    api_key:      pass the key explicitly (env var first, then the OS keyring).
    """
    if auth == "subscription":
        for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
            if os.environ.pop(var, None):
                log.info("auth=subscription: ignoring %s from the environment", var)
        return {}
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        try:
            import keyring

            key = keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
        except Exception:
            log.exception("could not read API key from keyring")
    if not key:
        raise BrainError("auth = \"api_key\" but no key found. Run `uv run oibang set-key` "
                         "or set ANTHROPIC_API_KEY.")
    return {"ANTHROPIC_API_KEY": key}


def load_persona(cfg: AppConfig) -> str:
    text = cfg.resolve(cfg.brain.persona_file).read_text(encoding="utf-8")
    return (text.replace("{lead_minutes}", str(cfg.reminders.default_lead_minutes))
                .replace("{snooze_minutes}", str(cfg.reminders.snooze_minutes)))


class Brain:
    def __init__(self, cfg: AppConfig, clock: Clock, repo: Repository, confirm: ConfirmationStore,
                 mcp_server, allowed_tools: list[str]):
        self.cfg = cfg
        self.clock = clock
        self.repo = repo
        self.confirm = confirm
        self._server = mcp_server
        self._allowed = allowed_tools
        self._client: ClaudeSDKClient | None = None
        self._lock = asyncio.Lock()
        self._turns = 0
        self._session_day = None

    def _options(self) -> ClaudeAgentOptions:
        b = self.cfg.brain
        env = resolve_auth_env(b.auth)
        env.update({
            "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
            "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
        })
        return ClaudeAgentOptions(
            model=b.model,
            effort=b.effort,
            system_prompt=load_persona(self.cfg),
            tools=[],                         # no built-in tools (files, bash, web...)
            mcp_servers={"oibang": self._server},
            allowed_tools=self._allowed,      # auto-approve only our tools
            permission_mode="dontAsk",        # deny anything else without prompting
            setting_sources=[],               # ignore CLAUDE.md / user settings on this machine
            strict_mcp_config=True,           # ignore other MCP servers configured on this machine
            max_turns=b.max_turns,
            include_partial_messages=True,
            cwd=str(self.cfg.data_path),
            env=env,
            stderr=lambda line: log.debug("cli: %s", line.rstrip()),
        )

    async def start(self) -> None:
        if self._client is not None:
            return
        self._client = ClaudeSDKClient(self._options())
        await self._client.connect()
        self._turns = 0
        self._session_day = self.clock.now().date()
        log.info("brain connected (model=%s, auth=%s)", self.cfg.brain.model, self.cfg.brain.auth)

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:
                log.debug("disconnect failed", exc_info=True)
            self._client = None

    async def reset(self) -> None:
        """Start a fresh conversation (tasks/reminders stay in the database)."""
        await self.close()
        await self.start()

    def _context_prefix(self) -> str:
        now = self.clock.now()
        parts = [f"sekarang: {self.clock.human(now)}"]
        last = self.repo.last_fired(within=timedelta(minutes=30))
        if last is not None:
            parts.append(f"pengingat terakhir yang bunyi: #{last.id} \"{last.message}\" "
                         f"jam {self.clock.human(last.last_fired_at, False)}")
        return "[" + "; ".join(parts) + "]"

    async def ask(self, text: str, on_text: Callable[[str], None] | None = None) -> str:
        """Send one user message; returns Claude's full reply text.

        `on_text` receives reply text as it streams (for printing or, later, TTS).
        """
        async with self._lock:
            if self._client is not None and (
                self._turns >= self.cfg.brain.session_max_turns or self.clock.now().date() != self._session_day
            ):
                log.info("rotating conversation session")
                await self.close()
            await self.start()
            self._turns += 1
            self.confirm.begin_turn()

            prompt = f"{self._context_prefix()}\n{text}"
            log.debug("user: %s", prompt)
            await self._client.query(prompt)

            chunks: list[str] = []
            streamed_any = False
            async for msg in self._client.receive_response():
                if isinstance(msg, StreamEvent):
                    ev = msg.event
                    if ev.get("type") == "content_block_delta" and ev.get("delta", {}).get("type") == "text_delta":
                        streamed_any = True
                        if on_text:
                            on_text(ev["delta"]["text"])
                elif isinstance(msg, AssistantMessage):
                    for block in msg.content:
                        if isinstance(block, TextBlock):
                            chunks.append(block.text)
                            if on_text and not streamed_any:
                                on_text(block.text)
                        elif isinstance(block, ToolUseBlock):
                            log.info("tool call: %s %s", block.name, block.input)
                    streamed_any = False
                elif isinstance(msg, ResultMessage):
                    # Cumulative for this session. On a subscription it is an
                    # API-price estimate, not a charge.
                    cost = getattr(msg, "total_cost_usd", None)
                    log.info("turn done: %s, %s ms, session est. cost=$%s", msg.subtype,
                             getattr(msg, "duration_ms", "?"), f"{cost:.4f}" if cost else "?")
                    if msg.is_error:
                        log.error("Claude turn failed: %s", getattr(msg, "result", msg.subtype))
                        if not chunks:
                            raise BrainError(f"Claude error: {getattr(msg, 'result', None) or msg.subtype}")
            reply = " ".join(c.strip() for c in chunks if c.strip())
            log.debug("oibang: %s", reply)
            return reply
