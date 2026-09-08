import assert from "node:assert/strict";
import test from "node:test";

import { WebSocketRunTransport } from "../dist/run_transport.js";

test("run transport correlates a desktop disposition to its summary", async () => {
  const frames = [];
  const transport = new WebSocketRunTransport((payload) => frames.push(JSON.parse(payload)));
  const summary = {
    type: "listing_summary",
    protocol_version: "1.0",
    request_id: "summary-one",
    run_id: "run-one",
    search_id: "gaming",
    parser_contract_version: "olx.kz-2026-09-08.1",
    observed_at: "2026-09-07T09:00:00Z",
    listing: {
      listing_id: "abc123",
      listing_url: "https://www.olx.kz/d/obyavlenie/laptop-IDabc123.html",
      title: "Laptop",
      price_text: null,
      location_date_text: null,
      preview_image_url: null,
    },
  };
  const pending = transport.submitSummary(summary, 1_000);
  assert.equal(frames.length, 1);
  assert.equal(
    transport.accept({
      type: "listing_disposition",
      protocol_version: "1.0",
      request_id: "reply-one",
      run_id: "run-one",
      reply_to: "summary-one",
      listing_id: "abc123",
      needs_detail: false,
    }),
    true,
  );
  assert.equal((await pending).needs_detail, false);
});

test("run transport rejects a mismatched listing reply", async () => {
  const transport = new WebSocketRunTransport(() => undefined);
  const pending = transport.submitSummary(
    {
      type: "listing_summary",
      protocol_version: "1.0",
      request_id: "summary-one",
      run_id: "run-one",
      search_id: "gaming",
      parser_contract_version: "olx.kz-2026-09-08.1",
      observed_at: "2026-09-07T09:00:00Z",
      listing: {
        listing_id: "abc123",
        listing_url: "https://www.olx.kz/d/obyavlenie/laptop-IDabc123.html",
        title: "Laptop",
        price_text: null,
        location_date_text: null,
        preview_image_url: null,
      },
    },
    1_000,
  );
  transport.accept({
    type: "listing_disposition",
    protocol_version: "1.0",
    request_id: "reply-one",
    run_id: "run-one",
    reply_to: "summary-one",
    listing_id: "wrong",
    needs_detail: false,
  });
  await assert.rejects(pending, /mismatched/);
});
