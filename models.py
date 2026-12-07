"""Strict extraction contract; validation does not establish correct intent."""
import re
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

Clearable = Literal['limit_price', 'algorithm', 'participation_cap', 'time_in_force', 'benchmark']

class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

class Order(StrictModel):
    action: Literal['NEW', 'AMEND', 'CANCEL']
    order_id: str | None
    instrument: str | None
    side: Literal['BUY', 'SELL', 'SELL_SHORT', 'BUY_TO_COVER'] | None
    quantity: int | None = Field(ge=1)
    quantity_unit: Literal['SHARES', 'LOTS', 'NOTIONAL'] | None
    order_type: Literal['MARKET', 'LIMIT'] | None
    limit_price: str | None
    currency: Literal['HKD', 'JPY', 'USD', 'SGD', 'AUD', 'NZD', 'TWD', 'KRW', 'INR', 'CNY', 'IDR', 'MYR', 'PHP', 'THB', 'VND', 'PKR', 'BDT', 'LKR'] | None
    notional: str | None
    algorithm: Literal['VWAP', 'TWAP', 'POV'] | None
    participation_cap: float | None = Field(gt=0, le=1, allow_inf_nan=False)
    time_in_force: Literal['DAY', 'IOC', 'FOK'] | None
    benchmark: Literal['CLOSE'] | None
    quantity_semantics: Literal['TOTAL', 'ADDITIONAL', 'REMAINING'] | None
    clear_fields: list[Clearable]

    @model_validator(mode='after')
    def consistent(self):
        for name in ('limit_price', 'notional'):
            value = getattr(self, name)
            if value is not None and (not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', value) or Decimal(value) <= 0):
                raise ValueError(f'{name} must be a positive plain decimal string')
        for name in ('instrument', 'order_id'):
            if getattr(self, name) is not None and not getattr(self, name).strip():
                raise ValueError(f'{name} cannot be blank')
        if len(set(self.clear_fields)) != len(self.clear_fields):
            raise ValueError('duplicate cleared field')
        for field in self.clear_fields:
            if getattr(self, field) is not None:
                raise ValueError('cannot set and clear the same field')
        if self.quantity_unit == 'NOTIONAL':
            if self.notional is None or self.quantity is not None or self.currency is None:
                raise ValueError('NOTIONAL requires amount, explicit currency and null quantity')
        elif self.notional is not None:
            raise ValueError('notional requires NOTIONAL unit')
        if self.quantity is not None and self.quantity_unit not in ('SHARES', 'LOTS'):
            raise ValueError('quantity requires SHARES or LOTS')
        if self.quantity_unit in ('SHARES', 'LOTS') and self.quantity is None:
            raise ValueError('share/lot unit requires quantity')
        if self.limit_price is not None and self.order_type != 'LIMIT':
            raise ValueError('a stated limit requires LIMIT order_type')
        if self.order_type == 'LIMIT' and self.limit_price is None:
            raise ValueError('LIMIT requires price')
        if self.action == 'NEW':
            if self.order_id is not None or self.quantity_semantics is not None or self.clear_fields:
                raise ValueError('NEW cannot target, amend or clear an existing order')
            if not self.instrument or not self.side or not self.quantity_unit:
                raise ValueError('NEW requires instrument, side and size')
        else:
            if not self.order_id or self.instrument is not None or self.side is not None:
                raise ValueError('AMEND/CANCEL require target ID and null instrument/side')
            fields = ('quantity', 'quantity_unit', 'order_type', 'limit_price', 'currency', 'notional', 'algorithm', 'participation_cap', 'time_in_force', 'benchmark', 'quantity_semantics')
            if self.action == 'CANCEL':
                if any(getattr(self, f) is not None for f in fields) or self.clear_fields:
                    raise ValueError('CANCEL cannot contain changes')
            else:
                substantive = ('quantity', 'notional', 'order_type', 'limit_price', 'algorithm', 'participation_cap', 'time_in_force', 'benchmark')
                if not any(getattr(self, f) is not None for f in substantive) and not self.clear_fields:
                    raise ValueError('AMEND requires a change')
                sized = self.quantity is not None or self.notional is not None
                if sized != (self.quantity_semantics is not None):
                    raise ValueError('size amendments require semantics; other amendments cannot have them')
                if self.currency is not None and self.quantity_unit != 'NOTIONAL':
                    raise ValueError('amendment currency must accompany notional sizing')
                if 'limit_price' in self.clear_fields and self.order_type is not None:
                    raise ValueError('clearing a limit does not infer a replacement order type')
        return self

class ParsedInstruction(StrictModel):
    status: Literal['PARSED', 'NEEDS_CLARIFICATION', 'NO_ACTION']
    orders: list[Order]
    issues: list[Literal['AMBIGUOUS_INSTRUMENT', 'AMBIGUOUS_QUANTITY', 'AMBIGUOUS_CURRENCY', 'MISSING_QUANTITY', 'MISSING_SIDE', 'MISSING_ORDER_CONTEXT', 'CONFLICTING_INSTRUCTION', 'INVALID_VALUE', 'UNSUPPORTED_INSTRUCTION', 'UNTRUSTED_CONTENT']]

    @model_validator(mode='after')
    def consistent(self):
        if len(self.issues) != len(set(self.issues)):
            raise ValueError('duplicate issues')
        if self.status == 'PARSED' and (not self.orders or self.issues):
            raise ValueError('PARSED requires orders and no issues')
        if self.status == 'NEEDS_CLARIFICATION' and (self.orders or not self.issues):
            raise ValueError('clarification requires issues and no orders')
        if self.status == 'NO_ACTION' and (self.orders or self.issues):
            raise ValueError('NO_ACTION requires empty orders and issues')
        return self
