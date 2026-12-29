import math
import sqlite3
import uuid
from datetime import datetime, date, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
import streamlit as st


DB_FILE = "parking_tickets.db"
ADMIN_PASSWORD = "admin123" 

ZONE_RATES = {
    "Zone A": Decimal("10.00"),  
    "Zone B": Decimal("7.00"),   
    "Zone C": Decimal("5.00"),   
}
DAILY_CAP = Decimal("40.00")  
GRACE_PERIOD_MINUTES = 15        
VAT_RATE = Decimal("0.15")       
DISCOUNT_CODES = {
    "KSU10": Decimal("0.10"),   
    "STAFF20": Decimal("0.20"),  
}



def init_db() -> None:
    """إنشاء جدول التذاكر إذا لم يكن موجوداً."""
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id TEXT PRIMARY KEY,
                plate_number TEXT,
                zone TEXT NOT NULL,
                entry_dt TEXT NOT NULL,
                exit_dt TEXT NOT NULL,
                duration_text TEXT NOT NULL,
                billed_hours INTEGER NOT NULL,
                subtotal REAL NOT NULL,
                discount_code TEXT,
                discount_amount REAL NOT NULL,
                vat REAL NOT NULL,
                total_due REAL NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def save_ticket(
    ticket_id: str,
    plate_number: str,
    zone: str,
    entry_dt: datetime,
    exit_dt: datetime,
    receipt: dict,
) -> None:
    """حفظ تذكرة جديدة في قاعدة البيانات."""
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute(
            """
            INSERT INTO tickets (
                ticket_id, plate_number, zone, entry_dt, exit_dt,
                duration_text, billed_hours, subtotal, discount_code,
                discount_amount, vat, total_due, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ticket_id,
                plate_number or "—",
                zone,
                entry_dt.strftime("%Y-%m-%d %H:%M"),
                exit_dt.strftime("%Y-%m-%d %H:%M"),
                receipt["duration_text"],
                receipt["billed_hours"],
                float(receipt["after_discount"]),
                receipt["discount_code"] or "—",
                float(receipt["discount_amount"]),
                float(receipt["vat"]),
                float(receipt["total_due"]),
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn.commit()


def fetch_all_tickets() -> list[dict]:
    """جلب جميع التذاكر المحفوظة مرتبة من الأحدث للأقدم."""
    with sqlite3.connect(DB_FILE) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM tickets ORDER BY created_at DESC"
        ).fetchall()
        return [dict(row) for row in rows]


def delete_ticket(ticket_id: str) -> None:
    """حذف تذكرة محددة من قاعدة البيانات."""
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute("DELETE FROM tickets WHERE ticket_id = ?", (ticket_id,))
        conn.commit()


def clear_all_tickets() -> None:
    """حذف جميع التذاكر (للتجربة أو التصفير)."""
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute("DELETE FROM tickets")
        conn.commit()



def round_money(amount: Decimal) -> Decimal:
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def format_duration(duration: timedelta) -> str:
    total_seconds = int(duration.total_seconds())
    days, remainder = divmod(total_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60
    parts = []
    if days > 0:
        parts.append(f"{days}d")
    if hours > 0:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    return " ".join(parts)


def calculate_parking_fee(
    entry_dt: datetime, exit_dt: datetime, zone: str, discount_code: str = ""
) -> dict:
    duration = exit_dt - entry_dt
    total_minutes = duration.total_seconds() / 60
    total_hours = Decimal(str(duration.total_seconds() / 3600))
    hourly_rate = ZONE_RATES[zone]

    if total_minutes <= GRACE_PERIOD_MINUTES:
        return {
            "grace_applied": True,
            "cap_applied": False,
            "duration_text": format_duration(duration),
            "billed_hours": 0,
            "hourly_rate": hourly_rate,
            "raw_fee": Decimal("0.00"),
            "subtotal": Decimal("0.00"),
            "discount_amount": Decimal("0.00"),
            "discount_code": "",
            "after_discount": Decimal("0.00"),
            "vat": Decimal("0.00"),
            "total_due": Decimal("0.00"),
            "full_days": 0,
        }

    total_billed_hours = math.ceil(total_hours)
    full_days = total_billed_hours // 24
    remaining_hours = total_billed_hours % 24
    raw_fee = Decimal(total_billed_hours) * hourly_rate

    days_fee = Decimal(full_days) * min(Decimal(24) * hourly_rate, DAILY_CAP)
    rem_fee = min(Decimal(remaining_hours) * hourly_rate, DAILY_CAP)
    subtotal = round_money(days_fee + rem_fee)
    cap_applied = subtotal < raw_fee

    code = discount_code.strip().upper()
    discount_rate = DISCOUNT_CODES.get(code, Decimal("0.00"))
    discount_amount = round_money(subtotal * discount_rate)
    after_discount = round_money(subtotal - discount_amount)

    vat = round_money(after_discount * VAT_RATE)
    total_due = round_money(after_discount + vat)

    return {
        "grace_applied": False,
        "cap_applied": cap_applied,
        "duration_text": format_duration(duration),
        "billed_hours": total_billed_hours,
        "hourly_rate": hourly_rate,
        "raw_fee": round_money(raw_fee),
        "subtotal": subtotal,
        "discount_amount": discount_amount,
        "discount_code": code if discount_rate > 0 else "",
        "after_discount": after_discount,
        "vat": vat,
        "total_due": total_due,
        "full_days": full_days,
    }


def build_receipt_text(
    ticket_id: str,
    plate_number: str,
    zone: str,
    entry_dt: datetime,
    exit_dt: datetime,
    receipt: dict,
) -> str:
    lines = [
        "========== PARKING RECEIPT ==========",
        f"Ticket ID     : {ticket_id}",
        f"Plate Number  : {plate_number or 'N/A'}",
        f"Parking Zone  : {zone}",
        f"Entry Time    : {entry_dt.strftime('%Y-%m-%d %H:%M')}",
        f"Exit Time     : {exit_dt.strftime('%Y-%m-%d %H:%M')}",
        f"Duration      : {receipt['duration_text']}",
        "-------------------------------------",
        f"Billed Hours  : {receipt['billed_hours']} hrs",
        f"Hourly Rate   : {receipt['hourly_rate']:.2f} SAR",
        f"Calculated Fee: {receipt['raw_fee']:.2f} SAR",
    ]
    if receipt["grace_applied"]:
        lines.append("Grace Period  : Applied (Free <= 15 mins)")
    if receipt["cap_applied"]:
        lines.append(f"Daily Cap     : Applied ({DAILY_CAP:.2f} SAR / 24h)")
    if receipt["discount_amount"] > 0:
        lines.append(
            f"Discount ({receipt['discount_code']}): -{receipt['discount_amount']:.2f} SAR"
        )
    lines.extend([
        f"Subtotal      : {receipt['after_discount']:.2f} SAR",
        f"VAT (15%)     : {receipt['vat']:.2f} SAR",
        "-------------------------------------",
        f"TOTAL DUE     : {receipt['total_due']:.2f} SAR",
        "=====================================",
    ])
    return "\n".join(lines)


def build_csv(tickets: list[dict]) -> str:
    """تحويل سجل التذاكر إلى نص CSV جاهز للتحميل."""
    headers = [
        "Ticket ID", "Plate", "Zone", "Entry", "Exit",
        "Duration", "Billed Hours", "Subtotal (SAR)",
        "Discount Code", "Discount (SAR)", "VAT (SAR)",
        "Total Due (SAR)", "Created At",
    ]
    lines = [",".join(headers)]
    for t in tickets:
        row = [
            t["ticket_id"], t["plate_number"], t["zone"], t["entry_dt"],
            t["exit_dt"], t["duration_text"], str(t["billed_hours"]),
            f"{t['subtotal']:.2f}", t["discount_code"],
            f"{t['discount_amount']:.2f}", f"{t['vat']:.2f}",
            f"{t['total_due']:.2f}", t["created_at"],
        ]
        lines.append(",".join(f'"{str(v)}"' for v in row))
    return "\n".join(lines)


def reset_form() -> None:
    now = datetime.now()
    st.session_state["plate_number"] = ""
    st.session_state["entry_date"] = now.date()
    st.session_state["entry_time"] = time(9, 0)
    st.session_state["exit_date"] = now.date()
    st.session_state["exit_time"] = time(12, 30)
    st.session_state["parking_zone"] = "Zone A"
    st.session_state["discount_code"] = ""



st.set_page_config(page_title="Parking Fee Calculator", page_icon="🅿️", layout="centered")
init_db()


page = st.sidebar.radio(
    "Navigation",
    ["🅿️ Fee Calculator", "📊 Admin Dashboard"],
)




if page == "🅿️ Fee Calculator":
    st.title("🅿️ Parking Fee Calculator")
    st.caption("Calculate realistic parking fees with multi-day support, grace period, discounts, and 15% VAT.")

    today = date.today()
    st.session_state.setdefault("plate_number", "")
    st.session_state.setdefault("entry_date", today)
    st.session_state.setdefault("entry_time", time(9, 0))
    st.session_state.setdefault("exit_date", today)
    st.session_state.setdefault("exit_time", time(12, 30))
    st.session_state.setdefault("parking_zone", "Zone A")
    st.session_state.setdefault("discount_code", "")

    with st.form("parking_fee_form"):
        st.subheader("1. Vehicle & Zone Details")
        col_plate, col_zone = st.columns(2)
        with col_plate:
            plate_number = st.text_input(
                "License Plate (Optional)",
                key="plate_number",
                placeholder="e.g., ABC 1234",
            )
        with col_zone:
            zone = st.selectbox(
                "Parking Zone",
                options=list(ZONE_RATES.keys()),
                format_func=lambda z: f"{z} ({ZONE_RATES[z]} SAR/hr)",
                key="parking_zone",
            )

        st.subheader("2. Entry & Exit Date/Time")
        entry_d_col, entry_t_col = st.columns(2)
        with entry_d_col:
            entry_date = st.date_input("Entry Date", key="entry_date")
        with entry_t_col:
            entry_time_val = st.time_input("Entry Time", key="entry_time")

        exit_d_col, exit_t_col = st.columns(2)
        with exit_d_col:
            exit_date = st.date_input("Exit Date", key="exit_date")
        with exit_t_col:
            exit_time_val = st.time_input("Exit Time", key="exit_time")

        discount_code = st.text_input(
            "Discount Code (Optional)",
            key="discount_code",
            placeholder="Try KSU10 or STAFF20",
        )

        calc_col, reset_col = st.columns([2, 1])
        with calc_col:
            calculate_clicked = st.form_submit_button("Calculate Fee", type="primary", use_container_width=True)
        with reset_col:
            reset_clicked = st.form_submit_button("Reset", type="secondary", use_container_width=True, on_click=reset_form)

    if calculate_clicked and not reset_clicked:
        entry_dt = datetime.combine(entry_date, entry_time_val)
        exit_dt = datetime.combine(exit_date, exit_time_val)

        if exit_dt < entry_dt:
            st.error("Error: Exit date/time cannot be earlier than entry date/time.")
        else:
            receipt = calculate_parking_fee(entry_dt, exit_dt, zone, discount_code)
            ticket_id = f"PK-{uuid.uuid4().hex[:8].upper()}"

            
            save_ticket(ticket_id, plate_number.strip().upper(), zone, entry_dt, exit_dt, receipt)

            st.subheader("🧾 Parking Receipt")
            st.caption(f"Ticket saved to database (ID: {ticket_id})")

            if receipt["grace_applied"]:
                st.success(f"Free grace period applied ({GRACE_PERIOD_MINUTES} minutes or less). No charge!")
            elif receipt["cap_applied"]:
                st.info(f"Daily cap applied ({DAILY_CAP:.2f} SAR per 24-hour cycle).")

            if discount_code.strip() and not receipt["discount_code"]:
                st.warning(f"Discount code '{discount_code.strip()}' is invalid or expired.")

            rows = [
                {"Item": "Ticket ID", "Amount": ticket_id},
                {"Item": "License Plate", "Amount": plate_number.strip().upper() or "—"},
                {"Item": "Parking Zone", "Amount": zone},
                {"Item": "Duration Parked", "Amount": receipt["duration_text"]},
                {"Item": "Billed Hours", "Amount": f"{receipt['billed_hours']} hours"},
                {"Item": "Hourly Rate", "Amount": f"{receipt['hourly_rate']:.2f} SAR"},
                {"Item": "Calculated Fee", "Amount": f"{receipt['raw_fee']:.2f} SAR"},
            ]
            if receipt["cap_applied"]:
                rows.append({"Item": "After Daily Cap", "Amount": f"{receipt['subtotal']:.2f} SAR"})
            if receipt["discount_amount"] > 0:
                rows.append({
                    "Item": f"Discount ({receipt['discount_code']})",
                    "Amount": f"-{receipt['discount_amount']:.2f} SAR",
                })
            rows.extend([
                {"Item": "Subtotal (Excl. VAT)", "Amount": f"{receipt['after_discount']:.2f} SAR"},
                {"Item": "VAT (15%)", "Amount": f"{receipt['vat']:.2f} SAR"},
                {"Item": "Total Amount Due", "Amount": f"{receipt['total_due']:.2f} SAR"},
            ])

            st.table(rows)

            receipt_text = build_receipt_text(
                ticket_id, plate_number.strip().upper(), zone, entry_dt, exit_dt, receipt
            )
            st.download_button(
                label="📥 Download Receipt (.txt)",
                data=receipt_text,
                file_name=f"parking_receipt_{ticket_id}.txt",
                mime="text/plain",
                use_container_width=True,
            )


else:
    st.title("📊 Admin Dashboard")
    st.caption("View revenue, zone demand, and manage saved parking tickets.")

   
    if not st.session_state.get("admin_authenticated", False):
        pwd = st.text_input("Enter Admin Password", type="password")
        if st.button("Login", type="primary"):
            if pwd == "MIS211446" :
                st.session_state["admin_authenticated"] = True
                st.rerun()
            else:
                st.error("Incorrect password.")
        st.stop()

    if st.sidebar.button("Logout"):
        st.session_state["admin_authenticated"] = False
        st.rerun()

    tickets = fetch_all_tickets()

    if not tickets:
        st.info("No tickets recorded yet. Calculate a fee from the Fee Calculator page first.")
    else:
        total_revenue = sum(t["total_due"] for t in tickets)
        total_vat = sum(t["vat"] for t in tickets)
        total_tickets = len(tickets)
        avg_ticket = total_revenue / total_tickets if total_tickets else 0.0

     
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Total Tickets", total_tickets)
        m2.metric("Total Revenue", f"{total_revenue:,.2f} SAR")
        m3.metric("Total VAT", f"{total_vat:,.2f} SAR")
        m4.metric("Avg. Ticket", f"{avg_ticket:,.2f} SAR")

        st.divider()

        
        st.subheader("Zone Breakdown")
        zone_summary = {z: {"Tickets": 0, "Revenue (SAR)": 0.0} for z in ZONE_RATES}
        for t in tickets:
            z = t["zone"]
            if z in zone_summary:
                zone_summary[z]["Tickets"] += 1
                zone_summary[z]["Revenue (SAR)"] += t["total_due"]

        zone_rows = [
            {
                "Zone": z,
                "Tickets": data["Tickets"],
                "Revenue (SAR)": f"{data['Revenue (SAR)']:,.2f}",
            }
            for z, data in zone_summary.items()
        ]
        st.table(zone_rows)

       
        st.bar_chart({z: zone_summary[z]["Tickets"] for z in zone_summary})

        st.divider()

       
        st.subheader("Ticket History")
        csv_data = build_csv(tickets)
        st.download_button(
            label="📥 Export All Tickets (.csv)",
            data=csv_data,
            file_name=f"parking_tickets_{date.today().isoformat()}.csv",
            mime="text/csv",
            use_container_width=True,
        )

        st.dataframe(tickets, use_container_width=True, hide_index=True)

      
        with st.expander("Manage / Delete Tickets"):
            ticket_ids = [t["ticket_id"] for t in tickets]
            selected_id = st.selectbox("Select Ticket ID to delete", ticket_ids)
            if st.button("Delete Selected Ticket", type="secondary"):
                delete_ticket(selected_id)
                st.success(f"Ticket {selected_id} deleted.")
                st.rerun()

            st.write("---")
            if st.button("Clear All Tickets", type="primary"):
                clear_all_tickets()
                st.warning("All tickets have been cleared.")
                st.rerun()
