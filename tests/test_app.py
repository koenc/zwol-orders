import unittest
from unittest.mock import patch
import json
import datetime

import app.database as db_mod
db_mod._USE_SQLITE = True

from app.config import Config
Config.DB_HOST = None
Config.AUTH_BYPASS_FOR_DEV = True

from app.main import app, format_dutch_date, get_week_label
from app.database import get_db, init_db
from app.services.silvasoft_service import silvasoft_client


class TestZwolOrdersApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config["TESTING"] = True
        app.config["SECRET_KEY"] = "test-secret-key"
        init_db()

    def setUp(self):
        self.client = app.test_client()

        # Vul wat proefdata in de database
        prefix = Config.DB_TABLE_PREFIX
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with get_db() as db:
            # Klant
            db.execute(f"DELETE FROM {prefix}customers WHERE customer_number = 'TEST_1'")
            db.execute(f"""
                INSERT INTO {prefix}customers (
                    customer_number, name, contact_person, email, phone, street, unit, postal_code, city, is_customer, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, ("TEST_1", "Café Het Bruine Paard", "Jan de Vries", "jan@bruinepaard.nl", "0612345678", "Markt", "10", "2671AA", "Naaldwijk", 1, now_str))

            # Producten:
            # - TEST_ZS: tonen in order app (1) en tonen op prijslijsten (1)
            # - TEST_BM: tonen in order app (1) en NIET op prijslijsten (0)
            # - TEST_PL: NIET in order app (0) en WEL op prijslijsten (1)
            db.execute(f"DELETE FROM {prefix}products WHERE article_number IN ('TEST_ZS', 'TEST_BM', 'TEST_PL')")
            prices_sample = json.dumps({"Horeca": 55.0, "Slijterij": 52.0})
            db.execute(f"""
                INSERT INTO {prefix}products (
                    article_number, name, short_name, show_in_order_app, show_on_price_list, category, price, vat_percentage, unit, prices_json, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, ("TEST_ZS", "Zuipschuit 33cl 24 stuks", "ZS", 1, 1, "Bier in fles", 62.48, 21.0, "Doos", prices_sample, now_str))

            db.execute(f"""
                INSERT INTO {prefix}products (
                    article_number, name, short_name, show_in_order_app, show_on_price_list, category, price, vat_percentage, unit, prices_json, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, ("TEST_BM", "Barre Mannen 33cl 24 stuks", "BM", 1, 0, "Bier in fles", 64.00, 21.0, "Doos", prices_sample, now_str))

            db.execute(f"""
                INSERT INTO {prefix}products (
                    article_number, name, short_name, show_in_order_app, show_on_price_list, category, price, vat_percentage, unit, prices_json, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, ("TEST_PL", "Exclusief Prijslijst Bier", "EP", 0, 1, "Bier in fles", 70.00, 21.0, "Doos", prices_sample, now_str))

            # Bestaande order
            db.execute(f"DELETE FROM {prefix}orders WHERE order_number = 'TEST_ORDER_999'")
            db.execute(f"""
                INSERT INTO {prefix}orders (
                    order_number, customer_number, customer_name, contact_person, phone,
                    address_street, address_unit, address_postal_code, address_city,
                    order_date, delivery_date, delivery_week, delivery_year,
                    status, reference, products_summary, order_lines_json, created_at, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, ("TEST_ORDER_999", "TEST_1", "Café Het Bruine Paard", "Jan de Vries", "0612345678",
                  "Markt", "10", "2671AA", "Naaldwijk", "30-10-2026", "31-10-2026", 44, 2026,
                  "Bevestigd", "Levering 31-10-2026", "2xZS, 1xBM",
                  json.dumps([{"Description": "Zuipschuit 33cl 24 stuks", "Quantity": 2}, {"Description": "Barre Mannen 33cl 24 stuks", "Quantity": 1}]),
                  now_str, now_str))

            # Mock sync log om netwerk calls tijdens tests te voorkomen
            db.execute(f"DELETE FROM {prefix}sync_log")
            db.execute(f"INSERT INTO {prefix}sync_log (sync_type, status, records_count, message, created_at) VALUES ('orders', 'success', 1, 'mock', '{now_str}')")
            db.execute(f"INSERT INTO {prefix}sync_log (sync_type, status, records_count, message, created_at) VALUES ('products', 'success', 2, 'mock', '{now_str}')")
            db.execute(f"INSERT INTO {prefix}sync_log (sync_type, status, records_count, message, created_at) VALUES ('customers', 'success', 1, 'mock', '{now_str}')")

    def test_health_endpoint(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data.get("status"), "healthy")

    def test_board_page(self):
        resp = self.client.get("/board")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("ZWOL ORDERS".encode(), resp.data)
        self.assertIn("Leveroverzicht".encode(), resp.data)

    def test_create_order_page(self):
        resp = self.client.get("/create")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Nieuwe Bierorder Invoeren".encode(), resp.data)
        self.assertIn("confirm-order-modal".encode(), resp.data)
        self.assertIn("confirm-items-tbody".encode(), resp.data)
        self.assertIn("btn-confirm-submit".encode(), resp.data)

    def test_api_products(self):
        resp = self.client.get("/api/products")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get("success"))
        names = [p["name"] for p in data["products"]]
        self.assertIn("Zuipschuit 33cl 24 stuks", names)
        self.assertIn("Barre Mannen 33cl 24 stuks", names)
        # Exclusief Prijslijst Bier heeft show_in_order_app = 0 en mag hier niet in voorkomen
        self.assertNotIn("Exclusief Prijslijst Bier", names)

    def test_price_list_product_filtering(self):
        from app.services.price_list_service import PriceListService
        data = PriceListService.get_price_list_data("Horeca")
        art_nos = [p["article_number"] for cat in data["categories"] for p in cat["products"]]

        # TEST_ZS en TEST_PL hebben show_on_price_list = 1 en moeten zichtbaar zijn
        self.assertIn("TEST_ZS", art_nos)
        self.assertIn("TEST_PL", art_nos)
        # TEST_BM heeft show_on_price_list = 0 en mag NIET op de prijslijst staan
        self.assertNotIn("TEST_BM", art_nos)

    def test_api_customers_search(self):
        resp = self.client.get("/api/customers?q=Bruine")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get("success"))
        self.assertTrue(any("Bruine Paard" in c["name"] for c in data["customers"]))

    def test_api_orders_kanban(self):
        resp = self.client.get("/api/orders")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get("success"))
        self.assertGreaterEqual(len(data.get("weeks", [])), 1)

    def test_api_order_detail(self):
        resp = self.client.get("/api/orders/TEST_ORDER_999")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get("success"))
        self.assertEqual(data["order"]["customer_name"], "Café Het Bruine Paard")
        self.assertEqual(len(data["order"]["order_lines"]), 2)

    def test_date_formatting(self):
        formatted = format_dutch_date("31-10-2026")
        self.assertTrue(formatted.endswith("okt"))
        self.assertEqual(format_dutch_date("02-12-2026"), "Wo 2 dec")
        week_label = get_week_label(2026, 44)
        self.assertTrue(len(week_label) > 0)
        # Test 2-part and 3-part conversion
        self.assertEqual(silvasoft_client._format_nl_date("2026-11-04"), "04-11-2026")
        self.assertTrue(silvasoft_client._format_nl_date("04-11").startswith("04-11-"))
        week, year = silvasoft_client._parse_week_and_year("04-11-2026")
        self.assertEqual(week, 45)
        self.assertEqual(year, 2026)
        week49, year2026 = silvasoft_client._parse_week_and_year("02-12-2026")
        self.assertEqual(week49, 49)
        self.assertEqual(year2026, 2026)

    def test_extract_date_from_reference(self):
        self.assertEqual(silvasoft_client._extract_date_from_reference("Levering 02-12-2026"), "02-12-2026")
        self.assertEqual(silvasoft_client._extract_date_from_reference("Levering 2-12-2026"), "02-12-2026")
        self.assertEqual(silvasoft_client._extract_date_from_reference("Levering: 02-12-2026"), "02-12-2026")
        self.assertEqual(silvasoft_client._extract_date_from_reference("Levering 02/12/2026"), "02-12-2026")
        self.assertEqual(silvasoft_client._extract_date_from_reference("02-12-2026"), "02-12-2026")
        self.assertEqual(silvasoft_client._extract_date_from_reference("Levering 18-11-2026"), "18-11-2026")
        self.assertIsNone(silvasoft_client._extract_date_from_reference("2026625"))
        self.assertIsNone(silvasoft_client._extract_date_from_reference("15 HV 10"))
        self.assertIsNone(silvasoft_client._extract_date_from_reference(""))
        self.assertIsNone(silvasoft_client._extract_date_from_reference(None))

    def test_resolve_delivery_date_consensus(self):
        fixed_today = datetime.date(2026, 12, 5)
        # Order 3114: Silvasoft DeliveryDate (regel & DeliveryPeriod=7 -> 12-12) aangepast, maar oude Ref nog 06-12
        self.assertEqual(
            silvasoft_client._resolve_delivery_date(
                order_date="05-12-2026",
                reference="Levering 06-12-2026",
                order_lines=[{"DeliveryDate": "12-12-2026"}],
                delivery_period=7,
                today=fixed_today,
            ),
            "12-12-2026",
        )
        # Order 3099: Referentie & DeliveryPeriod bijgewerkt naar 09-12, maar oude regeldatum nog 05-12
        self.assertEqual(
            silvasoft_client._resolve_delivery_date(
                order_date="04-12-2026",
                reference="Levering 09-12-2026",
                order_lines=[{"DeliveryDate": "05-12-2026"}],
                delivery_period=4,
                today=fixed_today,
            ),
            "09-12-2026",
        )
        # Order 3112: Leverdatum vandaag (05-12), Silvasoft clamped DeliveryPeriod=1 (06-12), maar Ref & regel zijn 05-12
        self.assertEqual(
            silvasoft_client._resolve_delivery_date(
                order_date="04-12-2026",
                reference="Levering 05-12-2026",
                order_lines=[{"DeliveryDate": "05-12-2026"}],
                delivery_period=1,
                today=fixed_today,
            ),
            "05-12-2026",
        )
        # Reguliere order zonder datum in referentie
        self.assertEqual(
            silvasoft_client._resolve_delivery_date(
                order_date="02-12-2026",
                reference="22 PR 12",
                order_lines=[{"DeliveryDate": "16-12-2026"}],
                delivery_period=11,
                today=fixed_today,
            ),
            "16-12-2026",
        )

    def test_api_create_order_validation(self):
        # Missing customer name
        resp = self.client.post("/api/orders", json={"items": [{"article_number": "123", "quantity": 1}]})
        self.assertEqual(resp.status_code, 400)
        # Missing items
        resp = self.client.post("/api/orders", json={"customer_name": "Test Klant", "items": []})
        self.assertEqual(resp.status_code, 400)

    def test_create_order_sets_delivery_period(self):
        self.assertEqual(silvasoft_client._calculate_delivery_period("01-12-2026", "02-12-2026"), 1)
        self.assertEqual(silvasoft_client._calculate_delivery_period("01-12-2026", "08-12-2026"), 7)
        self.assertEqual(silvasoft_client._calculate_delivery_period("02-12-2026", "01-12-2026"), 0)

        captured = {}

        def fake_request(method, endpoint, params=None, json_data=None):
            captured["method"] = method
            captured["endpoint"] = endpoint
            captured["payload"] = json_data
            return {"OrderNumber": "TEST_ORDER_PERIOD"}

        with patch.object(silvasoft_client, "_request", side_effect=fake_request):
            res = silvasoft_client.create_order(
                customer_number="126",
                customer_name="Slijterij De Westlandse Drankenboutique",
                order_date="2026-12-01",
                delivery_date="2026-12-02",
                reference="Levering 02-12-2026",
                items=[{"article_number": "12378", "quantity": 1, "name": "Afterbakkie 33cl 24 stuks", "short_name": "AB"}],
            )

        try:
            self.assertTrue(res.get("success"))
            self.assertEqual(captured["endpoint"], "addorder/")
            self.assertEqual(captured["payload"]["OrderDate"], "01-12-2026")
            self.assertEqual(captured["payload"]["DeliveryPeriod"], 1)
            self.assertEqual(captured["payload"]["OrderReference"], "Levering 02-12-2026")
            self.assertEqual(captured["payload"]["Order_Orderline"][0]["DeliveryDate"], "02-12-2026")
        finally:
            prefix = Config.DB_TABLE_PREFIX
            with get_db() as db:
                db.execute(f"DELETE FROM {prefix}orders WHERE order_number = 'TEST_ORDER_PERIOD'")

    def test_local_order_notes_and_sync_preservation(self):
        # 1. Create page bevat het Opmerkingen veld
        create_page = self.client.get("/create")
        self.assertEqual(create_page.status_code, 200)
        self.assertIn(b'id="notes"', create_page.data)

        captured_payload = {}

        def fake_request(method, endpoint, params=None, json_data=None):
            if endpoint == "addorder/":
                captured_payload.update(json_data or {})
                return {"OrderNumber": "TEST_ORDER_NOTES"}
            if endpoint == "listorders/":
                if (params or {}).get("offset", 0) == 0:
                    return [{
                        "OrderNumber": "TEST_ORDER_NOTES",
                        "OrderStatus": "Bevestigd",
                        "CustomerNumber": "TEST_1",
                        "CustomerName": "Café Het Bruine Paard",
                        "OrderDate": "01-12-2026",
                        "OrderReference": "Levering 02-12-2026",
                        "Order_Orderline": [{"ProductNumber": "TEST_ZS", "Description": "Zuipschuit", "Quantity": 2, "DeliveryDate": "02-12-2026"}],
                        "Order_Address": []
                    }]
                return []
            return []

        try:
            # 2. Aanmaken via POST /api/orders met opmerking (wordt NIET naar Silvasoft gestuurd)
            with patch.object(silvasoft_client, "_request", side_effect=fake_request):
                resp = self.client.post("/api/orders", json={
                    "customer_number": "TEST_1",
                    "customer_name": "Café Het Bruine Paard",
                    "order_date": "2026-12-01",
                    "delivery_date": "2026-12-02",
                    "reference": "Levering 02-12-2026",
                    "notes": "Afleveren bij achterdeur, vragen naar Jan.",
                    "items": [{"article_number": "TEST_ZS", "name": "Zuipschuit", "short_name": "ZS", "quantity": 2}],
                })
                self.assertEqual(resp.status_code, 200)
                data = resp.get_json()
                self.assertTrue(data.get("success"))
                self.assertEqual(data.get("notes"), "Afleveren bij achterdeur, vragen naar Jan.")
                self.assertNotIn("notes", captured_payload)
                self.assertNotIn("OrderNotes", captured_payload)

            # 3. Opmerking staat zowel in Kanban bord API (/api/orders) als detail API (/api/orders/<nr>)
            board_res = self.client.get("/api/orders").get_json()
            found_board = None
            for w in board_res.get("weeks", []):
                for o in w.get("orders", []):
                    if o.get("order_number") == "TEST_ORDER_NOTES":
                        found_board = o
            self.assertIsNotNone(found_board)
            self.assertEqual(found_board.get("notes"), "Afleveren bij achterdeur, vragen naar Jan.")

            detail_res = self.client.get("/api/orders/TEST_ORDER_NOTES").get_json()
            self.assertEqual(detail_res["order"].get("notes"), "Afleveren bij achterdeur, vragen naar Jan.")

            # 4. Silvasoft sync overschrijft de lokale opmerking NIET
            with patch.object(silvasoft_client, "_request", side_effect=fake_request):
                silvasoft_client.sync_orders()

            detail_after_sync = self.client.get("/api/orders/TEST_ORDER_NOTES").get_json()
            self.assertEqual(detail_after_sync["order"].get("notes"), "Afleveren bij achterdeur, vragen naar Jan.")
        finally:
            prefix = Config.DB_TABLE_PREFIX
            with get_db() as db:
                db.execute(f"DELETE FROM {prefix}orders WHERE order_number = 'TEST_ORDER_NOTES'")

    def test_scheduler_lifecycle(self):
        from app.scheduler import start_background_scheduler, stop_background_scheduler
        start_background_scheduler()
        stop_background_scheduler()

    def test_pwa_installability(self):
        # Manifest
        resp = self.client.get("/manifest.json")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data.get("display"), "standalone")
        self.assertGreaterEqual(len(data.get("icons", [])), 2)

        # Service Worker
        resp_sw = self.client.get("/sw.js")
        self.assertEqual(resp_sw.status_code, 200)
        self.assertIn("Service-Worker-Allowed", resp_sw.headers)

        # Icons
        resp_icon = self.client.get("/static/img/icon-192.png")
        self.assertEqual(resp_icon.status_code, 200)


if __name__ == "__main__":
    unittest.main()
