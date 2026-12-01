"""Registry se banne wali listen (Batch B, 2026-11-30): Tool Registry ko actions ka markazi source banana, purani haath
se likhi liston ko foran mitaye baghair.

Har function purani (legacy) list leta hai aur Registry se wahi list banata hai:
- dono BILKUL barabar hon: Registry wali list (wahi type: set / list / str) istemal hoti hai;
- farq ho, ya Registry load hi na ho sake (koi exception): purani list hi istemal hoti hai, aur console mein sirf
  action ke naamon ke saath farq (koi niji baat nahi). Is tarah koi action chupchap gayab nahi hota aur rawaiya nahi
  badalta.

Registry ka import function ke andar (lazy) aur try mein: tool_specs mein koi ghalti ho to bhi brain / memory / routine
ka import nahi tootta. Ye module sirf huzaifa.agent.tool_specs (jo sirf registry ko import karta hai) laata hai, is liye
circular import mumkin nahi. Import par koi kaam nahi.
"""

_ACTIONS_START = "Possible actions and their fields:\n"
_ACTIONS_END = "\n\nExamples (user -> JSON):"


def _registry():
    """REGISTRY, ya None (load na ho sake)."""
    try:
        from huzaifa.agent.tool_specs import REGISTRY
        return REGISTRY
    except Exception as e:  # noqa: BLE001
        print(f"(Tool Registry load nahi hui, purani listen istemal ho rahi hain: {type(e).__name__})")
        return None


def _same_set(what: str, legacy: set, build):
    """Set wali list: Registry se barabar ho to wahi (set), warna purani + console mein farq."""
    reg = _registry()
    if reg is None:
        return legacy
    try:
        value = set(build(reg))
    except Exception as e:  # noqa: BLE001
        print(f"(Registry se {what} nahi bani ({type(e).__name__}), purani list istemal ho rahi hai)")
        return legacy
    if value == set(legacy):
        return value
    print(f"(Registry ki {what} purani list se mukhtalif, purani istemal ho rahi hai: "
          f"kam {sorted(set(legacy) - value)}, zyada {sorted(value - set(legacy))})")
    return legacy


def private_actions(legacy: set) -> set:
    """brain._PRIVATE_ACTIONS: privacy LOCAL_ONLY wale tools."""
    return _same_set("niji actions ki list", legacy, lambda r: r.private_names())


def skip_memory(legacy: set) -> set:
    """memory._SKIP_FOR: skip_memory=True wale tools."""
    return _same_set("yaaddasht-skip list", legacy, lambda r: (n for n in r.names() if r.get(n).skip_memory))


def routine_steps(kind: str, legacy: set) -> set:
    """routine._QUIET_STEPS (kind="quiet") / _LOUD_STEPS (kind="loud")."""
    return _same_set(f"routine ({kind}) list", legacy, lambda r: r.routine_steps(kind))


def keyword_actions(legacy: list) -> list:
    """brain.KEYWORD_ACTIONS: [(naam, [alfaaz]), ...] keyword_rank ki tarteeb mein (tarteeb ahem: pehla jeetta hai)."""
    reg = _registry()
    if reg is None:
        return legacy
    try:
        value = reg.keyword_table()
    except Exception as e:  # noqa: BLE001
        print(f"(Registry se keyword list nahi bani ({type(e).__name__}), purani istemal ho rahi hai)")
        return legacy
    if value == [(a, list(w)) for a, w in legacy]:
        return value
    names_old, names_new = [a for a, _ in legacy], [a for a, _ in value]
    diff = [a for a, w in legacy if (a, list(w)) not in value]
    print(f"(Registry ki keyword list purani se mukhtalif, purani istemal ho rahi hai: tarteeb "
          f"{'wahi' if names_old == names_new else 'alag'}, farq wale actions {diff or names_new})")
    return legacy


def system_prompt(legacy: str) -> str:
    """SYSTEM_PROMPT: "Possible actions" wala hissa Registry ki prompt lines se, baaqi (shuru, misaalein, qawaid) wahi.
    Sirf tab jab Registry ka hissa purane hisse se BYTE ba BYTE barabar ho (is liye prompt ka text kabhi nahi badalta);
    warna purana prompt + console mein farq wale actions."""
    reg = _registry()
    if reg is None:
        return legacy
    try:
        start = legacy.index(_ACTIONS_START) + len(_ACTIONS_START)
        end = legacy.index(_ACTIONS_END, start)
        lines = reg.prompt_actions()
        block = "\n".join(lines)
    except Exception as e:  # noqa: BLE001
        print(f"(Registry se prompt ka hissa nahi bana ({type(e).__name__}), purana prompt istemal ho raha hai)")
        return legacy
    old = legacy[start:end]
    if block == old:
        return legacy[:start] + block + legacy[end:]
    old_lines = old.split("\n")
    diff = [ln.split('"action":"')[1].split('"')[0] if '"action":"' in ln else ln[:30]
            for ln in sorted(set(lines) ^ set(old_lines))]
    print(f"(Registry ki prompt lines purane prompt se mukhtalif, purana istemal ho raha hai: "
          f"{len(lines)} vs {len(old_lines)} lines, farq wale actions {sorted(set(diff))})")
    return legacy


def ui_skills():
    """Interface ki SKILLS list: [[label, "off"|"ai"], ...]. Tarteeb tool_specs.UI_SKILL_ORDER se, sirf woh labels jo
    kisi tool ke ui_skills mein hon (order mein na ho to aakhir mein). Registry na ho / masla: None (interface purani
    static list dikhata hai)."""
    reg = _registry()
    if reg is None:
        return None
    try:
        from huzaifa.agent import tool_specs
        used = []
        for name in reg.names():
            for skill in reg.get(name).ui_skills:
                if skill not in used:
                    used.append(skill)
        order = list(getattr(tool_specs, "UI_SKILL_ORDER", ()))
        items = [s for s in order if s in used] + [s for s in used if s not in order]
        return [[label, tag] for label, tag in items] or None
    except Exception as e:  # noqa: BLE001
        print(f"(Registry se UI skills nahi banin ({type(e).__name__}), interface purani list dikhayega)")
        return None
