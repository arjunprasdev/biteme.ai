"""`voice_turn` task (B7): one Voice Lounge turn. Same durable steps as `assistant_turn` (B4) — fast path
`open → tool_1 → reply` or orchestrated `open → (model_i → tools_i)×≤6 → reply` — with:
  input {text, text_en?, language, channel:'voice', conversation_id, route, stt_confidence?, confirmed?}
* tools run with ActionExecutor channel 'voice' (action_log.channel = voice, meal_logs.source = voice);
* fast replies use spoken wording (`prompts.voice_reply`) and are translated into `language`;
* the model is told to reply in `language` with 1–2 spoken sentences;
* a barge-in (app.assistant.interrupt) ends the model stream and finishes the turn with `interrupted: true`.
`confirmed` is the only resume key (a parked confirm_write; the user said "yes").
"""
from __future__ import annotations

from app.assistant import orchestrator as o
from app.tasks.assistant_turn import steps
from app.tasks.runner import TaskDef, register_task

register_task(TaskDef(kind="voice_turn", steps=steps, finish=o.collect_result, max_attempts=2,
                      resume_keys=frozenset({"confirmed"})))
