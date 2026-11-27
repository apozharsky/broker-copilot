"""Bounded context window for a ticket thread (AC-THR-*, AC-FB-4).

The co-pilot answers the last customer message. Earlier messages are context for follow-ups; they are untrusted
data like the message itself. Nothing outside the thread (other tickets, other customers) is ever added.
"""
from __future__ import annotations

from dataclasses import dataclass

from .schemas import Message, Ticket

MAX_CURRENT_CHARS = 4000
MAX_HISTORY_MESSAGES = 6
MAX_HISTORY_CHARS = 4000
MAX_REQUEST_CHARS = 8000


@dataclass
class Window:
    ticket: Ticket
    history_truncated: bool = False
    current_truncated: bool = False
    rejected: bool = False          # request too large to process: no model call at all


def build_window(ticket: Ticket) -> Window:
    total = sum(len(m.text) for m in ticket.messages) + len(ticket.subject)
    if total > MAX_REQUEST_CHARS * 4:           # absurdly large: do not even copy it around
        return Window(Ticket(ticket.ticket_id, "", ticket.subject[:200], ticket.customer_id), rejected=True)

    current = ticket.text
    cur_trunc = len(current) > MAX_CURRENT_CHARS
    if cur_trunc:
        current = current[:MAX_CURRENT_CHARS]

    hist = ticket.history[-MAX_HISTORY_MESSAGES:]
    hist_trunc = len(ticket.history) > len(hist)
    kept: list[Message] = []
    used = 0
    for m in reversed(hist):
        remaining = MAX_HISTORY_CHARS - used
        if remaining <= 0:
            hist_trunc = True
            break
        text = m.text
        if len(text) > remaining:
            text = text[-remaining:]
            hist_trunc = True
        kept.append(Message(m.role, text, m.ts))
        used += len(text)
    kept.reverse()

    rejected = total > MAX_REQUEST_CHARS
    thread = kept + [Message("customer", current, "")]
    return Window(Ticket(ticket.ticket_id, current, ticket.subject, ticket.customer_id, thread),
                  history_truncated=hist_trunc, current_truncated=cur_trunc, rejected=rejected)
