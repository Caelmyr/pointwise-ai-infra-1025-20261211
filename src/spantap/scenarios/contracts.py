from dataclasses import dataclass


@dataclass(frozen=True)
class Setting:
    count: int
    workers: int
    multiline: bool = False

    def __post_init__(self):
        if not 1 <= self.count <= 30000 or not 1 <= self.workers <= 100:
            raise ValueError('fixture dimensions outside bounds')

    def histogram(self):
        whole, extra = divmod(self.count, self.workers)
        return {f'w{worker}': whole + (worker < extra) for worker in range(self.workers)
                if whole or worker < extra}
