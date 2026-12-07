"""Single-call HK schema experiment. Only structural defaults are supplied."""
from typing import Annotated, Literal, get_args

from pydantic import Field, TypeAdapter, create_model

from models import Order, ParsedInstruction, StrictModel
from parser import decode_json, system_prompt


def leg_model(action, names, required_values):
    fields = {'action': (Literal[action], ...)}
    for name in names.split():
        field = Order.model_fields[name]
        annotation = field.rebuild_annotation()
        if name in required_values:
            annotation, = [kind for kind in get_args(field.annotation) if kind is not type(None)]
            if field.metadata:
                annotation = Annotated[annotation, *field.metadata]
        fields[name] = (annotation, ...)
    return create_model(action.title() + 'Leg', __base__=StrictModel, **fields)


TERMS = 'quantity quantity_unit order_type limit_price currency notional algorithm participation_cap time_in_force benchmark'
New = leg_model('NEW', 'instrument side ' + TERMS, {'instrument', 'side', 'quantity_unit'})
Amend = leg_model('AMEND', 'order_id ' + TERMS + ' quantity_semantics clear_fields', {'order_id'})
Cancel = leg_model('CANCEL', 'order_id', {'order_id'})


class Parsed(StrictModel):
    status: Literal['PARSED']
    orders: list[New | Amend | Cancel] = Field(min_length=1)


class Clarification(StrictModel):
    status: Literal['NEEDS_CLARIFICATION']
    issues: ParsedInstruction.model_fields['issues'].annotation = Field(min_length=1)


class NoAction(StrictModel):
    status: Literal['NO_ACTION']


WIRE = TypeAdapter(Parsed | Clarification | NoAction)


def wire_prompt(schema):
    import json
    policy_prompt, marker, _ = system_prompt().rpartition('\nOUTPUT SCHEMA:\n')
    if not marker:
        raise ValueError('Original prompt schema marker is missing')
    return (policy_prompt + '\nFor this output format, emit exactly the fields of the chosen status '
            'and action branches. Omitted inapplicable fields are restored to null or empty arrays '
            'by the application.' + marker + json.dumps(schema))


def adapt(wire_value):
    branch = WIRE.validate_python(wire_value, strict=True).model_dump()
    orders = []
    for leg in branch.get('orders', []):
        canonical = dict.fromkeys(Order.model_fields)
        canonical['clear_fields'] = []
        orders.append(dict(canonical, **leg))
    return ParsedInstruction.model_validate({
        'status': branch['status'], 'orders': orders, 'issues': branch.get('issues', [])
    }).model_dump()


def decode_wire(raw):
    return adapt(decode_json(raw))
