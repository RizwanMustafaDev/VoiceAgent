"""Tool Registry (Phase 1, Qadam 1): Huzaifa ke har action (tool) ki maloomat ek jagah.

Ahem usool:
- Ye module SIRF Python standard library istemal karta hai. Kisi Huzaifa module (actions, brain, jarvis waghaira)
  ko import nahi karta, taake circular import ka koi khatra na ho.
- Registry koi kaam khud nahi chalata. risk / privacy / network / confirm abhi SIRF maloomat (metadata) hain: in se
  koi hifazati faisla nahi hota. Asal haan/nahi pehle ki tarah handlers ke andar hi hai.
- Handler jorna (bind) maloomat se alag hai: Tool frozen hai, handlers Registry ki alag dict mein.
- REGISTRY ek hi instance hai. Abhi (Qadam 1) koi module isay import ya istemal nahi karta, aur koi handler bind
  nahi hota.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional


class Risk(Enum):
    SAFE = "safe"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Privacy(Enum):
    PUBLIC = "public"          # action khud niji list (_PRIVATE_ACTIONS) mein nahi
    LOCAL_ONLY = "local_only"  # action niji list mein hai: hybrid mein sirf laptop ka AI (Ollama)


class Net(Enum):
    OFFLINE = "offline"    # handler khud koi network request nahi karta
    ONLINE = "online"      # handler ko apna kaam karne ke liye network request lazmi
    OPTIONAL = "optional"  # handler network aazmata hai, lekin us ke baghair bhi chal jata hai


class Confirm(Enum):
    NONE = "none"                # handler mein koi haan/nahi nahi
    ALWAYS = "always"            # kaam karne se pehle hamesha haan/nahi
    SETTING = "setting"          # confirm(setting_applies=True): config "confirm_before_send" par mabni
    CONDITIONAL = "conditional"  # sirf kuch haalat mein haan/nahi (tafseel confirm_note mein)


ROUTINE_KINDS = ("quiet", "loud")
UI_TAGS = ("off", "ai")


@dataclass(frozen=True)
class Tool:
    """Ek action ki maloomat. Koi handler ya kaam yahan nahi.

    prompt_line: SYSTEM_PROMPT (brain.py) wali line harf ba harf, format-template shakal mein (yani "{{" / "}}"
        jaise wahan likhe hain, .format() se pehle).
    keywords / keyword_rank: brain.KEYWORD_ACTIONS ke alfaaz aur tarteeb (1 = sab se pehle). Na hon to () / None.
    risk / network / confirm: None = source mein wazeh nahi, abhi tay nahi kiya gaya.
    routine: routine.py ke _QUIET_STEPS ("quiet") / _LOUD_STEPS ("loud"), ya None.
    ui_skills: index.html ki SKILLS list ke (label, tag) jinhein ye action pura karta hai; tag "off" ya "ai".
    """
    name: str
    prompt_line: str
    keywords: tuple = ()
    keyword_rank: Optional[int] = None
    risk: Optional[Risk] = None
    privacy: Privacy = Privacy.PUBLIC
    skip_memory: bool = False
    network: Optional[Net] = None
    confirm: Optional[Confirm] = None
    confirm_note: str = ""
    routine: Optional[str] = None
    ui_skills: tuple = ()

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Tool ka naam khaali nahi ho sakta")
        if not isinstance(self.prompt_line, str) or not self.prompt_line.strip():
            raise ValueError(f"Tool '{self.name}': prompt_line khaali nahi ho sakti")
        if not isinstance(self.keywords, tuple) or not all(isinstance(k, str) and k for k in self.keywords):
            raise ValueError(f"Tool '{self.name}': keywords ghair-khaali strings ka tuple hon")
        if bool(self.keywords) != (self.keyword_rank is not None):
            raise ValueError(f"Tool '{self.name}': keywords aur keyword_rank dono hon ya dono na hon")
        if self.keyword_rank is not None and (isinstance(self.keyword_rank, bool)
                                              or not isinstance(self.keyword_rank, int) or self.keyword_rank < 1):
            raise ValueError(f"Tool '{self.name}': keyword_rank 1 ya us se bara int ho")
        if self.risk is not None and not isinstance(self.risk, Risk):
            raise ValueError(f"Tool '{self.name}': risk ghalat")
        if not isinstance(self.privacy, Privacy):
            raise ValueError(f"Tool '{self.name}': privacy ghalat")
        if not isinstance(self.skip_memory, bool):
            raise ValueError(f"Tool '{self.name}': skip_memory True/False ho")
        if self.network is not None and not isinstance(self.network, Net):
            raise ValueError(f"Tool '{self.name}': network ghalat")
        if self.confirm is not None and not isinstance(self.confirm, Confirm):
            raise ValueError(f"Tool '{self.name}': confirm ghalat")
        if self.routine is not None and self.routine not in ROUTINE_KINDS:
            raise ValueError(f"Tool '{self.name}': routine sirf {ROUTINE_KINDS} ya None")
        if not isinstance(self.ui_skills, tuple) or not all(
                isinstance(s, tuple) and len(s) == 2 and isinstance(s[0], str) and s[0] and s[1] in UI_TAGS
                for s in self.ui_skills):
            raise ValueError(f"Tool '{self.name}': ui_skills (label, 'off'|'ai') ka tuple ho")


class Registry:
    """Tools ki list (darj karne ki tarteeb mehfooz) aur alag se handlers. Koi kaam khud nahi chalata."""

    def __init__(self):
        self._tools = {}     # naam -> Tool (dict darj karne ki tarteeb yaad rakhti hai = prompt ki tarteeb)
        self._handlers = {}  # naam -> handler(plan, command); maloomat se bilkul alag

    def register(self, tool: Tool) -> Tool:
        if not isinstance(tool, Tool):
            raise TypeError("Sirf Tool darj ho sakta hai")
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' pehle se darj hai (ek naam do dafa nahi)")
        if tool.keyword_rank is not None:
            for other in self._tools.values():
                if other.keyword_rank == tool.keyword_rank:
                    raise ValueError(f"keyword_rank {tool.keyword_rank} pehle se '{other.name}' ka hai "
                                     f"('{tool.name}' ke liye alag rank chahiye, warna tarteeb ghair wazeh)")
        self._tools[tool.name] = tool
        return tool

    def get(self, name: str) -> Optional[Tool]:
        """Naam ka Tool, ya None (anjaan naam)."""
        return self._tools.get(name) if isinstance(name, str) else None

    def names(self) -> tuple:
        """Saare naam, darj karne ki tarteeb mein."""
        return tuple(self._tools)

    def bind(self, name: str, handler: Callable) -> None:
        """Darj tool ke saath handler(plan, command) jorna. Anjaan naam, ghair-callable ya dobara jorna = error."""
        if name not in self._tools:
            raise KeyError(f"Tool '{name}' darj nahi, handler nahi jora ja sakta")
        if not callable(handler):
            raise TypeError(f"Tool '{name}' ka handler callable nahi")
        if name in self._handlers:
            raise ValueError(f"Tool '{name}' ka handler pehle se jora hua hai")
        self._handlers[name] = handler

    def handler(self, name: str) -> Optional[Callable]:
        """Jora hua handler, ya None (koi nahi jora). Registry isay khud kabhi nahi chalata."""
        return self._handlers.get(name) if isinstance(name, str) else None

    def keyword_table(self) -> list:
        """brain.KEYWORD_ACTIONS ki shakal: [(naam, [alfaaz]), ...], keyword_rank ki tarteeb mein."""
        ranked = sorted((t for t in self._tools.values() if t.keyword_rank is not None),
                        key=lambda t: t.keyword_rank)
        return [(t.name, list(t.keywords)) for t in ranked]

    def private_names(self) -> frozenset:
        """brain._PRIVATE_ACTIONS ki shakal: privacy LOCAL_ONLY wale naam."""
        return frozenset(t.name for t in self._tools.values() if t.privacy is Privacy.LOCAL_ONLY)

    def routine_steps(self, kind: str) -> frozenset:
        """routine.py ke _QUIET_STEPS (kind="quiet") / _LOUD_STEPS (kind="loud") ki shakal."""
        if kind not in ROUTINE_KINDS:
            raise ValueError(f"routine kind sirf {ROUTINE_KINDS}")
        return frozenset(t.name for t in self._tools.values() if t.routine == kind)

    def prompt_actions(self) -> list:
        """SYSTEM_PROMPT ki action lines, darj karne ki tarteeb mein (format-template shakal, "{{" / "}}" samet)."""
        return [t.prompt_line for t in self._tools.values()]


REGISTRY = Registry()
