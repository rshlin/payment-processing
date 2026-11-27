class DomainError(Exception):
    pass


class InvalidAmountError(DomainError):
    pass


class InvalidTransitionError(DomainError):
    pass
