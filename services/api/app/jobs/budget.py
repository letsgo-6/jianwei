"""预算守卫：90% 广播预警，超出 budget_cap 触发暂停。"""

from dataclasses import dataclass


@dataclass(slots=True)
class BudgetCheck:
    """单次预算检查状态。"""

    warn_90: bool
    exceeded: bool
    spent: float
    cap: float


class BudgetGuard:
    """在每个工作单元完成后检查累计花费是否触及 90% 预警线或超出预算上限。"""

    def __init__(self, budget_cap: float, initial_spent: float = 0.0) -> None:
        self.budget_cap = float(budget_cap)
        self.spent = float(initial_spent)
        self._warned_90 = self.spent >= self.budget_cap * 0.9

    def add_cost(self, delta: float) -> BudgetCheck:
        self.spent = round(self.spent + max(0.0, float(delta)), 6)
        warn_now = False
        if not self._warned_90 and self.spent >= self.budget_cap * 0.9:
            self._warned_90 = True
            warn_now = True
        return BudgetCheck(
            warn_90=warn_now,
            exceeded=self.spent > self.budget_cap,
            spent=self.spent,
            cap=self.budget_cap,
        )
