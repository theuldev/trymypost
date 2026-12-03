import { describe, expect, it, vi } from "vitest";
import { createQueryErrorReporter } from "./queryErrors";

describe("global query error reporting", () => {
  it("reports a localized connection failure and suppresses bursts", () => {
    let now = 10_000;
    const report = vi.fn();
    const reporter = createQueryErrorReporter(
      report,
      () => "pt-BR",
      () => now,
    );

    reporter(new Error("connection refused"));
    reporter(new Error("connection refused"));

    expect(report).toHaveBeenCalledOnce();
    expect(report).toHaveBeenCalledWith(
      "Não foi possível conectar ao serviço TryMyPost.",
    );

    now += 5_001;
    reporter(new Error("connection refused"));
    expect(report).toHaveBeenCalledTimes(2);
  });

  it("reports HTTP failures in English", () => {
    const report = vi.fn();
    const reporter = createQueryErrorReporter(report, () => "en-US");

    reporter({ response: { status: 503 } });

    expect(report).toHaveBeenCalledWith(
      "TryMyPost service returned an error (HTTP 503).",
    );
  });
});
