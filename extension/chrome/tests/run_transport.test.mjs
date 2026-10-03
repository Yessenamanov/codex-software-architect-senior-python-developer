import assert from "node:assert/strict";
import test from "node:test";

import { WebSocketRunTransport } from "../dist/run_transport.js";

function summary(requestId = "summary-one") {
  return {
    type: "listing_summary",
    protocol_version: "2.1",
    request_id: requestId,
    run_id: "run-one",
    search_id: "gaming",
    parser_contract_version: "olx.kz-2026-10-03.1",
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
}

test("run transport correlates a desktop acknowledgement to its summary", async () => {
  const frames = [];
  const transport = new WebSocketRunTransport((payload) => frames.push(JSON.parse(payload)));
  const pending = transport.submitSummary(summary(), 1_000);
  assert.equal(frames.length, 1);
  assert.equal(
    transport.accept({
      type: "summary_ack",
      protocol_version: "2.1",
      request_id: "reply-one",
      run_id: "run-one",
      reply_to: "summary-one",
      listing_id: "abc123",
      candidate_count: 1,
    }),
    true,
  );
  assert.equal((await pending).listing_id, "abc123");
});

test("run transport rejects a mismatched listing reply", async () => {
  const transport = new WebSocketRunTransport(() => undefined);
  const pending = transport.submitSummary(summary(), 1_000);
  transport.accept({
    type: "summary_ack",
    protocol_version: "2.1",
    request_id: "reply-one",
    run_id: "run-one",
    reply_to: "summary-one",
    listing_id: "wrong",
  });
  await assert.rejects(pending, /mismatched/);
});

test("run transport rejects duplicate in-flight request IDs without replacing the first", async () => {
  const frames = [];
  const transport = new WebSocketRunTransport((payload) => frames.push(JSON.parse(payload)));
  const first = transport.submitSummary(summary("same-id"), 1_000);
  const duplicate = transport.submitSummary(summary("same-id"), 1_000);

  await assert.rejects(duplicate, /Duplicate collection request ID/);
  assert.equal(frames.length, 1);

  transport.accept({
    type: "summary_ack",
    protocol_version: "2.1",
    request_id: "reply-one",
    run_id: "run-one",
    reply_to: "same-id",
    listing_id: "abc123",
  });
  assert.equal((await first).listing_id, "abc123");
});

test("run transport correlates one ordered detail plan", async () => {
  const frames = [];
  const transport = new WebSocketRunTransport((payload) => frames.push(JSON.parse(payload)));
  const pending = transport.requestDetailPlan({
    type: "summary_phase_complete", protocol_version: "2.1", request_id: "phase-one",
    run_id: "run-one", discovered_count: 1,
  }, 1_000);
  assert.equal(frames[0].type, "summary_phase_complete");
  transport.accept({ type: "detail_plan", protocol_version: "2.1", request_id: "plan-one",
    run_id: "run-one", reply_to: "phase-one", listing_ids: ["abc123"], target_processed_count: 1, max_detail_attempts: 3 });
  assert.deepEqual((await pending).listing_ids, ["abc123"]);
});


test("skip acknowledgement correlates exact run request and listing identities", async () => {
  for (const wrong of [false, true]) {
    const frames = [];
    const transport = new WebSocketRunTransport(payload => frames.push(JSON.parse(payload)));
    const message = { type: "detail_skipped", protocol_version: "2.1", request_id: "skip-one",
      run_id: "run-one", listing_id: "abc123", reason: "listing_removed",
      result_code: "listing_removed", navigation_attempt_count: 1 };
    const pending = transport.submitSkip(message, 1000);
    assert.equal(frames[0].type, "detail_skipped");
    assert.equal(transport.accept({ type: "detail_skipped_ack", protocol_version: "2.1",
      request_id: "reply-one", reply_to: "skip-one", run_id: "run-one",
      listing_id: wrong ? "other" : "abc123" }), true);
    if (wrong) await assert.rejects(pending, /mismatched/);
    else assert.equal((await pending).listing_id, "abc123");
  }
});
