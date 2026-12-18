import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from audit import Money, Observation, audit_observations, parse_money, run_controls

def obs(item, locale, surface, raw, currency=None):
    return Observation(item, locale, surface, raw, currency, "test-v1",
        url="https://example.invalid/menu", tax_basis="included", jurisdiction="TR",
        price_role="active", quantity_basis="per_person",
        valid_from="2026-12-19T00:00:00+03:00", valid_through="2026-12-20T00:00:00+03:00",
        availability="in_stock", region="TR-34", variant="standard", selector=".price",
        position=1, observed_at="2026-12-19T01:00:00+03:00", exponent_source="ISO4217",
        rounding_mode="half_up", rounding_increment=1, rounding_stage="display", source_id="test-source", source_uri="https://example.invalid/source.json", source_retrieved_at="2026-12-19T00:30:00+03:00", source_content_hash="b"*64, source_precedence=1)

class AuditTest(unittest.TestCase):
    def test_canonical_money_across_formats_and_scales(self):
        self.assertEqual(parse_money("1.250,50 €", locale="de-DE"), Money(125050, "EUR", 2))
        self.assertEqual(parse_money("1,250.50", currency="USD", locale="en-US"), Money(125050, "USD", 2))
        self.assertEqual(parse_money("¥1,250", locale="ja-JP"), Money(1250, "JPY", 0))
        self.assertEqual(parse_money("1.25 KWD", locale="en-KW"), Money(1250, "KWD", 3))
        self.assertEqual(parse_money("١٢٥٠٫٥٠ ₺", locale="ar-TR"), Money(125050, "TRY", 2))

    def test_ambiguous_separator_is_unresolved_not_clean(self):
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            parse_money("1.250", currency="EUR", locale="fr-FR")

    def test_missing_surface_blocks_clean(self):
        rows = [obs("dish", "", "source", 725, "TRY"),
                obs("dish", "en", "visible", "₺725.00"),
                obs("dish", "en", "schema", 725, "TRY"),
                obs("dish", "ar", "visible", "725 TL")]
        result = audit_observations(rows, expected_locales=["en", "ar"])
        self.assertEqual(result["verdict"], "unresolved")
        self.assertEqual(result["evidence"]["coverage"], 0.75)
        self.assertEqual(result["axes"]["evidence_state"], "partial")

    def test_visible_schema_source_mismatch_and_hash(self):
        rows = [obs("dish", "", "source", 725, "TRY")]
        for locale in ("en", "ar"):
            rows.append(obs("dish", locale, "visible", "690 TL" if locale == "ar" else "725 TL"))
            rows.append(obs("dish", locale, "schema", 725, "TRY"))
        result = audit_observations(rows, expected_locales=["en", "ar"])
        self.assertEqual(result["verdict"], "mismatch")
        self.assertEqual(len(result["findings"]), 1)
        self.assertEqual(result["findings"][0]["locale"], "ar")
        self.assertEqual(len(result["evidence_hash"]), 64)

    def test_complete_equivalent_formatting_is_clean(self):
        rows = [obs("dish", "", "source", "1250.50", "EUR")]
        for locale, raw in (("de", "1.250,50 €"), ("en", "€1,250.50")):
            rows.append(obs("dish", locale, "visible", raw))
            rows.append(obs("dish", locale, "schema", 1250.50, "EUR"))
        result = audit_observations(rows, expected_locales=["de", "en"])
        self.assertEqual(result["verdict"], "clean")
        self.assertEqual(result["evidence"]["coverage"], 1.0)

    def test_missing_required_tuple_blocks_clean_and_carries_provenance(self):
        rows = [obs("dish", "", "source", 725, "TRY"),
                obs("dish", "en", "visible", "725 TL"),
                obs("dish", "en", "schema", 725, "TRY")]
        rows[1] = Observation(**{**rows[1].__dict__, "tax_basis": None})
        result = audit_observations(rows, expected_locales=["en"],
                                    generated_at="2026-12-19T02:00:00+03:00")
        self.assertEqual(result["verdict"], "unresolved")
        self.assertEqual(result["checker_version"], "pricetruth-audit/3.0.0")
        self.assertEqual(len(result["input_hash"]), 64)
        self.assertEqual(result["provenance"]["source_versions"], ["test-v1"])
        self.assertEqual(result["evidence"]["separable_denominator"], 2)
        self.assertEqual(result["evidence"]["conservative_denominator"], 2)

    def test_same_number_wrong_context_is_finding_with_raw_provenance(self):
        rows = [obs("dish", "", "source", 725, "TRY"),
                obs("dish", "en", "visible", "725 TL"),
                obs("dish", "en", "schema", 725, "TRY")]
        rows[1] = Observation(**{**rows[1].__dict__, "price_role": "member"})
        result = audit_observations(rows, expected_locales=["en"])
        self.assertEqual(result["verdict"], "mismatch")
        finding = result["findings"][0]
        self.assertEqual(finding["kind"], "context_mismatch")
        self.assertEqual(finding["raw_value"], "725 TL")
        self.assertEqual(finding["selector"], ".price")
        self.assertEqual(finding["expected"]["money"]["amount_minor"], 72500)
        self.assertEqual(finding["shown"]["price_role"], "member")

    def test_controls_separate_fault_recall_and_false_alarms(self):
        result = run_controls()
        self.assertEqual(result["fault_recall"], 1.0)
        self.assertEqual(result["false_alarm_rate"], 0.0)
        self.assertEqual(result["separable_denominator"], 58)
        self.assertEqual(result["conservative_denominator"], 62)
        self.assertEqual(len(result["cases"]), 26)
        self.assertTrue(all(c["passed"] for c in result["cases"]))

if __name__ == "__main__":
    unittest.main()

class RegionalSourceTupleTest(unittest.TestCase):
    def test_legitimate_regional_and_variant_prices_clean(self):
        rows=[]
        for region,variant,price in (("TR-34","standard",725),("TR-06","standard",690),("TR-34","large",900),("TR-06","large",850)):
            rows.append(Observation(**{**obs("dish","","source",price,"TRY").__dict__,"region":region,"variant":variant}))
            for surface in ("visible","schema"):
                rows.append(Observation(**{**obs("dish","en",surface,price,"TRY").__dict__,"region":region,"variant":variant}))
        result=audit_observations(rows,expected_locales=["en"],expected_regions=["TR-34","TR-06"],expected_variants=["standard","large"],generated_at="2026-12-19T02:00:00+03:00",max_source_age_seconds=86400)
        self.assertEqual(result["verdict"],"clean")
        self.assertEqual(result["evidence"]["source_tuples"],4)
        self.assertEqual(result["evidence"]["expected_cells"],8)
        self.assertEqual(len(result["trace_attributes"]["verify_spans"]),8)
        self.assertEqual(result["trace_attributes"]["root"]["pricetruth.contract_version"],"evidence-tuple-v3-regional")

    def test_other_region_price_is_mismatch_not_borrowed_truth(self):
        rows=[obs("dish","","source",725,"TRY"),
              Observation(**{**obs("dish","","source",690,"TRY").__dict__,"region":"TR-06"}),
              obs("dish","en","visible",725,"TRY"),obs("dish","en","schema",725,"TRY"),
              Observation(**{**obs("dish","en","visible",725,"TRY").__dict__,"region":"TR-06"}),
              Observation(**{**obs("dish","en","schema",690,"TRY").__dict__,"region":"TR-06"})]
        result=audit_observations(rows,expected_locales=["en"])
        self.assertEqual(result["verdict"],"mismatch")
        self.assertEqual(result["findings"][0]["region"],"TR-06")
        self.assertEqual(result["findings"][0]["expected"]["money"]["amount_minor"],69000)

    def test_stale_or_unprovenanced_source_blocks_clean(self):
        base=[obs("dish","","source",725,"TRY"),obs("dish","en","visible",725,"TRY"),obs("dish","en","schema",725,"TRY")]
        stale=[Observation(**{**base[0].__dict__,"source_retrieved_at":"2026-12-17T00:30:00+03:00"}),*base[1:]]
        result=audit_observations(stale,expected_locales=["en"],generated_at="2026-12-19T02:00:00+03:00",max_source_age_seconds=86400)
        self.assertEqual(result["verdict"],"unresolved")
        self.assertTrue(any(u["reason"]=="source_stale" for u in result["unresolved"]))
        missing=[Observation(**{**base[0].__dict__,"source_id":None}),*base[1:]]
        result=audit_observations(missing,expected_locales=["en"],generated_at="2026-12-19T02:00:00+03:00",max_source_age_seconds=86400)
        self.assertEqual(result["verdict"],"unresolved")
