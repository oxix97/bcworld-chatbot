from ..domain.models import Review


class SessionRepository:
    def __init__(self, state):
        self.state = state

    def read(self):
        if "review" not in self.state:
            self.save(Review())
        return self.state["review"]

    def save(self, r):
        self.state["review"] = r

    def reset(self):
        self.state.clear()
