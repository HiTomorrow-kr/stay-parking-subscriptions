import argparse
import json
import sys

from . import db, notifications, outbox, payments, subscriptions


def _print_ok(data) -> None:
    print(json.dumps({"ok": True, "data": data}, ensure_ascii=False))


def _print_err(message: str) -> None:
    print(json.dumps({"ok": False, "error": message}, ensure_ascii=False))


def _resolve_id(conn, args: argparse.Namespace) -> int:
    """Resolves --id/--plate/--room (mutually exclusive) to a subscription id."""
    if args.room is not None:
        return subscriptions.find_active_by_room(conn, args.room)["id"]
    if args.plate is not None:
        return subscriptions.find_active_by_plate(conn, args.plate)["id"]
    return args.id


def _cmd_register(conn, args: argparse.Namespace):
    return subscriptions.register(
        conn,
        plate_number=args.plate,
        start_date=args.start_date,
        end_date=args.end_date,
        room=args.room,
        guest_name=args.guest_name,
        monthly_fee=args.monthly_fee,
        created_by=args.created_by,
    )


def _cmd_list(conn, args: argparse.Namespace):
    return subscriptions.list_subscriptions(conn, status=args.status)


def _cmd_show(conn, args: argparse.Namespace):
    return subscriptions.get_with_status(conn, _resolve_id(conn, args))


def _cmd_update(conn, args: argparse.Namespace):
    return subscriptions.update(
        conn,
        _resolve_id(conn, args),
        end_date=args.end_date,
        guest_name=args.guest_name,
        monthly_fee=args.monthly_fee,
    )


def _cmd_deactivate(conn, args: argparse.Namespace):
    return subscriptions.deactivate(conn, _resolve_id(conn, args))


def _cmd_pay(conn, args: argparse.Namespace):
    return payments.mark_paid(
        conn,
        _resolve_id(conn, args),
        args.date,
        amount=args.amount,
        note=args.note,
        created_by=args.created_by,
    )


def _cmd_payments(conn, args: argparse.Namespace):
    return payments.list_payments(conn, _resolve_id(conn, args))


def _cmd_delete_payment(conn, args: argparse.Namespace):
    return payments.delete_payment(conn, args.payment_id)


def _cmd_check_expiry(conn, args: argparse.Namespace):
    return notifications.check_expiry(conn)


def _cmd_check_payments(conn, args: argparse.Namespace):
    return notifications.check_payments(conn)


def _cmd_prune_outbox(conn, args: argparse.Namespace):
    return {"deleted": outbox.prune_sent(conn, older_than_days=args.older_than_days)}


def _cmd_outbox_pending(conn, args: argparse.Namespace):
    return [{"id": row["id"], "message": row["message"]} for row in outbox.fetch_unsent(conn)]


def _cmd_outbox_mark_sent(conn, args: argparse.Namespace):
    outbox.mark_sent(conn, args.id)
    return {"id": args.id}


def _add_lookup_args(parser: argparse.ArgumentParser) -> None:
    """Adds the mutually exclusive --id/--plate/--room group read by _resolve_id."""
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--id", type=int)
    group.add_argument("--plate")
    group.add_argument("--room")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="stay-parking-subscriptions")
    sub = parser.add_subparsers(dest="command", required=True)

    p_register = sub.add_parser("register", help="Register a new monthly parking subscription")
    p_register.add_argument("--plate", required=True)
    p_register.add_argument("--start-date", required=True, help="YYYY-MM-DD")
    p_register.add_argument("--end-date", help="YYYY-MM-DD (omit for an open-ended subscription)")
    p_register.add_argument("--room", required=True)
    p_register.add_argument("--guest-name")
    p_register.add_argument("--monthly-fee", type=int)
    p_register.add_argument("--created-by")
    p_register.set_defaults(func=_cmd_register)

    p_list = sub.add_parser("list", help="List subscriptions")
    p_list.add_argument("--status", choices=["active", "expired", "cancelled"])
    p_list.set_defaults(func=_cmd_list)

    p_deactivate = sub.add_parser("deactivate", help="Cancel a subscription")
    _add_lookup_args(p_deactivate)
    p_deactivate.set_defaults(func=_cmd_deactivate)

    p_pay = sub.add_parser("pay", help="Record a payment for a subscription")
    _add_lookup_args(p_pay)
    p_pay.add_argument("--date", help="YYYY-MM-DD (defaults to today)")
    p_pay.add_argument("--amount", type=int, help="Amount paid (defaults to the monthly fee)")
    p_pay.add_argument("--note")
    p_pay.add_argument("--created-by")
    p_pay.set_defaults(func=_cmd_pay)

    p_payments = sub.add_parser("payments", help="List a subscription's payment history")
    _add_lookup_args(p_payments)
    p_payments.set_defaults(func=_cmd_payments)

    p_delete_payment = sub.add_parser("delete-payment", help="Delete a mistakenly recorded payment")
    p_delete_payment.add_argument("--payment-id", type=int, required=True)
    p_delete_payment.set_defaults(func=_cmd_delete_payment)

    p_update = sub.add_parser(
        "update", help="Update a subscription's end date, guest name, or fee without resetting payment history"
    )
    _add_lookup_args(p_update)
    p_update.add_argument("--end-date", help="YYYY-MM-DD")
    p_update.add_argument("--guest-name")
    p_update.add_argument("--monthly-fee", type=int)
    p_update.set_defaults(func=_cmd_update)

    p_show = sub.add_parser("show", help="Show full details for a subscription")
    _add_lookup_args(p_show)
    p_show.set_defaults(func=_cmd_show)

    p_check = sub.add_parser("check-expiry", help="Scan subscriptions and queue expiry notifications")
    p_check.set_defaults(func=_cmd_check_expiry)

    p_check_pay = sub.add_parser("check-payments", help="Scan subscriptions and queue payment-due reminders")
    p_check_pay.set_defaults(func=_cmd_check_payments)

    p_prune = sub.add_parser("prune-outbox", help="Delete delivered notifications older than the retention window")
    p_prune.add_argument("--older-than-days", type=int, default=30)
    p_prune.set_defaults(func=_cmd_prune_outbox)

    p_pending = sub.add_parser("outbox-pending", help="List queued notifications not yet delivered")
    p_pending.set_defaults(func=_cmd_outbox_pending)

    p_mark_sent = sub.add_parser("outbox-mark-sent", help="Mark a queued notification as delivered")
    p_mark_sent.add_argument("--id", type=int, required=True)
    p_mark_sent.set_defaults(func=_cmd_outbox_mark_sent)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    conn = db.connect()
    try:
        data = args.func(conn, args)
    except ValueError as e:
        _print_err(str(e))
        return 1
    finally:
        conn.close()
    _print_ok(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
