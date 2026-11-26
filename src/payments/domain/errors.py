class DomainError(Exception):
    pass


class InvalidAmount(DomainError):  # noqa: N818
    pass


class InvalidTransition(DomainError):  # noqa: N818
    pass
