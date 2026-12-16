import re
from datetime import date, datetime
from decimal import Decimal

from .db import Invalid


def day(value, field="date"):
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value or ""):
            raise ValueError
        d = date.fromisoformat(value)
        if d.year in (1, 9999):
            raise ValueError
        return d
    except ValueError:
        raise Invalid(field, "Укажите существующую дату в формате ГГГГ-ММ-ДД.")


def moment(d, value, field="start"):
    if not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", value or ""):
        raise Invalid(field, "Укажите время в формате ЧЧ:ММ.")
    return datetime.combine(d, datetime.strptime(value, "%H:%M").time())


def interval(d, start, end):
    a, b = moment(d, start), moment(d, end, "end")
    if a >= b:
        raise Invalid("end", "Окончание должно быть позже начала.")
    return a, b


def number(data, key, low=1, high=2**63 - 1):
    try:
        n = int(data.get(key, ""))
        if low <= n <= high:
            return n
    except (ValueError, TypeError):
        pass
    raise Invalid(
        key, f"Нужно целое число от {low} до {high}." if high < 10**9 else "Выберите значение."
    )


def text(data, key, limit=200, required=True):
    value = data.get(key, "").strip()
    if not value and required:
        raise Invalid(key, "Заполните поле.")
    if len(value) > limit or "\0" in value:
        raise Invalid(key, f"Введите текст длиной до {limit} символов.")
    return value


def kopecks(value):
    if not re.fullmatch(r"[0-9]{1,12}([.,][0-9]{1,2})?", value.strip()):
        raise Invalid("price", "Укажите неотрицательную цену с точностью до копеек.")
    return int(Decimal(value.strip().replace(",", ".")) * 100)
