from copilot import context as ctx
from copilot.schemas import Message, Ticket


def test_plain_text_is_a_thread_of_one():
    t = Ticket("t", "hello")
    assert [m.role for m in t.messages] == ["customer"] and t.full_text == "hello" and t.history == []


def test_text_is_the_last_customer_message_of_a_thread():
    t = Ticket("t", messages=[Message("customer", "q1"), Message("agent", "a1"), Message("customer", "q2")])
    assert t.text == "q2" and [m.text for m in t.history] == ["q1", "a1"]


def test_history_window_keeps_the_last_messages_within_limits():
    msgs = []
    for i in range(10):
        msgs += [Message("customer", "c%d " % i + "x" * 100), Message("agent", "a%d" % i)]
    msgs.append(Message("customer", "final question"))
    w = ctx.build_window(Ticket("t", messages=msgs))
    assert w.history_truncated and len(w.ticket.history) <= ctx.MAX_HISTORY_MESSAGES
    assert w.ticket.text == "final question" and not w.rejected


def test_history_char_budget_is_enforced():
    big = "y" * 3000
    w = ctx.build_window(Ticket("t", messages=[Message("customer", big), Message("agent", big), Message("customer", "q")]))
    assert sum(len(m.text) for m in w.ticket.history) <= ctx.MAX_HISTORY_CHARS and w.history_truncated


def test_oversized_last_message_is_cut_and_flagged():
    w = ctx.build_window(Ticket("t", "z" * 5000))
    assert w.current_truncated and len(w.ticket.text) == ctx.MAX_CURRENT_CHARS


def test_oversized_request_is_rejected_without_copying_everything():
    w = ctx.build_window(Ticket("t", "z" * (ctx.MAX_REQUEST_CHARS * 5)))
    assert w.rejected and w.ticket.text == ""
