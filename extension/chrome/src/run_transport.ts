import type {
  ClientRunMessage,
  ListingAcceptedMessage,
  ListingDetailMessage,
  ListingDispositionMessage,
  ListingSummaryMessage,
  ServerMessage,
} from "./protocol.js";
import type { CollectorRunTransport } from "./run_controller.js";

type CorrelatedReply = ListingDispositionMessage | ListingAcceptedMessage;

interface PendingReply {
  runId: string;
  listingId: string;
  expectedType: CorrelatedReply["type"];
  resolve(message: CorrelatedReply): void;
  reject(error: Error): void;
  timer: ReturnType<typeof setTimeout>;
}

export class WebSocketRunTransport implements CollectorRunTransport {
  private readonly pending = new Map<string, PendingReply>();

  constructor(private readonly sendRaw: (payload: string) => void) {}

  async send(message: ClientRunMessage): Promise<void> {
    this.sendRaw(JSON.stringify(message));
  }

  async submitSummary(
    message: ListingSummaryMessage,
    timeoutMs: number,
  ): Promise<ListingDispositionMessage> {
    const reply = await this.requestReply(message, "listing_disposition", timeoutMs);
    return reply as ListingDispositionMessage;
  }

  async submitDetail(
    message: ListingDetailMessage,
    timeoutMs: number,
  ): Promise<ListingAcceptedMessage> {
    const reply = await this.requestReply(message, "listing_accepted", timeoutMs);
    return reply as ListingAcceptedMessage;
  }

  accept(message: ServerMessage): boolean {
    if (message.type !== "listing_disposition" && message.type !== "listing_accepted") {
      return false;
    }
    const pending = this.pending.get(message.reply_to);
    if (pending === undefined) {
      return true;
    }
    this.pending.delete(message.reply_to);
    clearTimeout(pending.timer);
    if (
      message.type !== pending.expectedType ||
      message.run_id !== pending.runId ||
      message.listing_id !== pending.listingId
    ) {
      pending.reject(new Error("Desktop sent a mismatched collection reply"));
    } else {
      pending.resolve(message);
    }
    return true;
  }

  rejectAll(reason: string): void {
    for (const [requestId, pending] of this.pending) {
      this.pending.delete(requestId);
      clearTimeout(pending.timer);
      pending.reject(new Error(reason));
    }
  }

  private requestReply(
    message: ListingSummaryMessage | ListingDetailMessage,
    expectedType: CorrelatedReply["type"],
    timeoutMs: number,
  ): Promise<CorrelatedReply> {
    if (this.pending.has(message.request_id)) {
      return Promise.reject(new Error("Duplicate collection request ID"));
    }
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(message.request_id);
        reject(new Error("Desktop collection reply timed out"));
      }, timeoutMs);
      this.pending.set(message.request_id, {
        runId: message.run_id,
        listingId: message.listing.listing_id,
        expectedType,
        resolve,
        reject,
        timer,
      });
      try {
        this.sendRaw(JSON.stringify(message));
      } catch (error) {
        this.pending.delete(message.request_id);
        clearTimeout(timer);
        reject(error instanceof Error ? error : new Error("Desktop connection failed"));
      }
    });
  }
}
