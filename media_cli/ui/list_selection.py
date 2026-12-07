"""Shared selection and slash-filter editing state for list screens."""
from dataclasses import dataclass, field

from types import SimpleNamespace
from .smart_filter import TEXT_FIELDS, compile_filter, accept_field_completion, filter_value_options
from .selection_intent import SelectionIntent

@dataclass
class ListSelection:
    entries: list[tuple[str, dict]]
    current: str
    selected: int = 0
    query: str = ""
    filtering: bool = False
    cursor: int = 0
    bottom: bool = True
    scroll_start: int = 0
    filter_schema: tuple = TEXT_FIELDS
    selection_intent: SelectionIntent = field(default_factory=SelectionIntent, repr=False)

    def visible(self):
        plan = compile_filter(self.query, self.filter_schema)
        return [i for i, (key, meta) in enumerate(self.entries)
                if plan.matches(f"{meta.get('name', key)} {meta.get('hint', '')}", dict(meta.get('filter_values', ())))]

    def selectable(self):
        return [i for i in self.visible() if not self.entries[i][1].get("disabled", False)]

    def key(self, key):
        self.selection_intent.observe(key, editing=self.filtering)
        if key in ("CTRL_C", "EOF", "") or (key in ("q", "Q") and not self.filtering):
            return -2
        if key == "ESC":
            if self.filtering:
                self.query, self.cursor, self.filtering = "", 0, False
            else:
                return -1
        elif key == "/" and not self.filtering:
            self.filtering = True
        elif key in ("LEFT", "RIGHT") and self.filtering:
            completed = accept_field_completion(self.query, self.filter_schema, filter_value_options(
                (SimpleNamespace(filter_values=meta.get('filter_values', ())) for _, meta in self.entries), self.filter_schema,
            )) if key == 'RIGHT' and self.cursor == len(self.query) else self.query
            if completed != self.query:
                self.query, self.cursor = completed, len(completed)
            else:
                self.cursor = max(0, min(len(self.query), self.cursor + (-1 if key == "LEFT" else 1)))
        elif key in ("UP", "DOWN", "HOME", "END") and not (self.filtering and key in ("HOME", "END")):
            visible = self.selectable()
            if visible:
                pos = visible.index(self.selected) if self.selected in visible else 0
                if key in ("HOME", "END"):
                    pos = 0 if key == "HOME" else len(visible) - 1
                else:
                    pos = (pos + (-1 if key == "UP" else 1)) % len(visible)
                self.selected = visible[pos]
        elif key == "ENTER":
            if self.selected in self.selectable():
                return self.selected
        elif self.filtering:
            if key == "CTRL_U":
                self.query, self.cursor = "", 0
            elif key in ("HOME", "END"):
                self.cursor = 0 if key == "HOME" else len(self.query)
            elif key == "BACKSPACE" and self.cursor:
                self.query = self.query[:self.cursor - 1] + self.query[self.cursor:]
                self.cursor -= 1
            elif key == "DELETE":
                self.query = self.query[:self.cursor] + self.query[self.cursor + 1:]
            elif len(key) == 1 and key.isprintable():
                self.query = self.query[:self.cursor] + key + self.query[self.cursor:]
                self.cursor += 1
            visible = self.selectable()
            if visible and self.selected not in visible:
                self.selected = visible[0]
        return None

