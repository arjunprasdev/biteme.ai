"""Repository container. Services depend on `Repos`, never on the pool, so tests can inject fakes."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Repos:
    users: Any
    foods: Any
    menus: Any
    recos: Any
    meals: Any
    reminders: Any
    habits: Any
    # v3.1 (migrations 006-008); optional so the v1 in-memory fakes keep working until phases need them.
    tasks: Any = None
    outbox: Any = None
    actions: Any = None
    memory: Any = None
    food_graph: Any = None
    context: Any = None
    evals: Any = None


def build_repos(pool) -> Repos:
    from .actions import ActionLogRepo
    from .context import ContextRepo
    from .evals import EvalRepo
    from .food_graph import FoodGraphRepo
    from .foods import FoodsRepo
    from .habits import HabitsRepo
    from .meals import MealsRepo
    from .memory import MemoryRepo
    from .menus import MenuRepo
    from .outbox import OutboxRepo
    from .recos import RecoRepo
    from .reminders import RemindersRepo
    from .tasks import TasksRepo
    from .users import UsersRepo
    return Repos(users=UsersRepo(pool), foods=FoodsRepo(pool), menus=MenuRepo(pool), recos=RecoRepo(pool),
                 meals=MealsRepo(pool), reminders=RemindersRepo(pool), habits=HabitsRepo(pool),
                 tasks=TasksRepo(pool), outbox=OutboxRepo(pool), actions=ActionLogRepo(pool),
                 memory=MemoryRepo(pool), food_graph=FoodGraphRepo(pool), context=ContextRepo(pool),
                 evals=EvalRepo(pool))
