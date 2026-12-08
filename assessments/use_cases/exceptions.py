class AssessmentError(Exception):
    pass


class ExamUnavailable(AssessmentError):
    pass


class RosterAccessDenied(AssessmentError):
    pass


class AttemptClosed(AssessmentError):
    pass


class AttemptNotFound(AssessmentError):
    pass


class InvalidAnswer(AssessmentError):
    pass


class InvalidExam(AssessmentError):
    pass


class InvalidGrade(AssessmentError):
    pass


class OperationNotAllowed(AssessmentError):
    pass
