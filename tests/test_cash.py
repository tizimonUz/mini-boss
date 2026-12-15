"""Kassa: $ va so'm alohida, dollar o'zicha so'mga aylanmaydi; ayirboshlash."""
from conftest import d0, err, make_raw, ok
from test_sales import produce


def test_cash_by_currency_and_exchange(staff):
    boss, seller = staff["boss"], staff["seller"]
    make_raw(boss, kg="10", price="2.50", currency_="USD")  # 25 $
    ok(boss.post("/expenses", {"filial_id": 1, "name": "Ip (bozorlik)", "amount": "150000", "currency": "UZS",
                               "date": d0()}), 201)
    ok(boss.post("/expenses", {"filial_id": 1, "name": "Tugma", "amount": "4", "currency": "USD", "date": d0()}), 201)
    m = produce(boss, 1, 20)
    ok(seller.put(f"/seller/prices/{m['id']}", {"price": "7.50", "currency": "USD"}))
    c = ok(seller.post("/clients", {"full_name": "A"}), 201)
    ok(seller.post("/sales", {"client_id": c["id"], "date": d0(), "items": [
        {"model_id": m["id"], "qty": 10}, {"model_id": m["id"], "qty": 2, "price": "90000", "currency": "UZS"}]}), 201)
    k = ok(boss.get("/cash"))
    assert k["usd"]["sales_in"] == "75.00" and k["usd"]["raw_out"] == "25.00" and k["usd"]["expense_out"] == "4.00"
    assert k["usd"]["net"] == "46.00" and k["balance_usd"] == "46.00"
    assert k["uzs"]["sales_in"] == "180000.00" and k["uzs"]["expense_out"] == "150000.00"
    # produce() xomashyosi so'mda: 100 kg × 40000
    assert k["uzs"]["raw_out"] == "4000000.00"
    x = ok(boss.post("/cash/exchanges", {"usd_amount": "40", "rate": "12850", "date": d0()}), 201)
    assert x["uzs_amount"] == 514000
    k = ok(boss.get("/cash"))
    assert k["balance_usd"] == "6.00" and k["uzs"]["exchange_in"] == "514000.00"
    ok(boss.post("/cash/exchanges", {"direction": "uzs_to_usd", "usd_amount": "10", "rate": "12900",
                                     "date": d0()}), 201)
    k = ok(boss.get("/cash"))
    assert k["balance_usd"] == "16.00" and k["uzs"]["exchange_out"] == "129000.00"
    assert ok(boss.get("/cash/exchanges"))["total"] == 2
    ok(boss.delete(f"/cash/exchanges/{x['id']}"))
    assert ok(boss.get("/cash"))["balance_usd"] == "56.00"
    err(seller.get("/cash"), 403)
    err(staff["store"].post("/cash/exchanges", {"usd_amount": "1", "rate": "1", "date": d0()}), 403)
