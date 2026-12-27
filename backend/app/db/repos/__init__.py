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


def build_repos(pool) -> Repos:
    from .foods import FoodsRepo
    from .habits import HabitsRepo
    from .meals import MealsRepo
    from .menus import MenuRepo
    from .recos import RecoRepo
    from .reminders import RemindersRepo
    from .users import UsersRepo
    return Repos(users=UsersRepo(pool), foods=FoodsRepo(pool), menus=MenuRepo(pool), recos=RecoRepo(pool),
                 meals=MealsRepo(pool), reminders=RemindersRepo(pool), habits=HabitsRepo(pool))
