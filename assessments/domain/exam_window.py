from datetime import datetime


def is_exam_active(
    start_window: datetime,
    end_window: datetime,
    is_manually_locked: bool,
    moment: datetime,
) -> bool:
    return start_window <= moment < end_window and not is_manually_locked
