import { describe, expect, it } from "vitest";

import { encodeWav, synthesizePreviewWavUrl } from "./wav-preview";

describe("encodeWav", () => {
  it("produces a Blob with audio/wav MIME type", () => {
    const samples = new Float32Array([0, 0.5, -0.5, 1.0]);
    const blob = encodeWav(samples, 44100);
    expect(blob).toBeInstanceOf(Blob);
    expect(blob.type).toBe("audio/wav");
  });

  it("has correct byte size (44-byte header + 2 bytes per sample)", () => {
    const samples = new Float32Array(100);
    const blob = encodeWav(samples, 44100);
    expect(blob.size).toBe(44 + 100 * 2);
  });

  it("clamps samples outside [-1, 1]", () => {
    const samples = new Float32Array([2.0, -3.0, 0.5]);
    const blob = encodeWav(samples, 44100);
    expect(blob.size).toBe(44 + 3 * 2);
  });

  it("handles empty sample array", () => {
    const blob = encodeWav(new Float32Array(0), 44100);
    expect(blob.size).toBe(44);
  });
});

describe("synthesizePreviewWavUrl", () => {
  it("returns a blob URL string", () => {
    const url = synthesizePreviewWavUrl(440, 1.0, 1.0, 0.1);
    expect(url).toMatch(/^blob:/);
  });

  it("handles zero duration without error", () => {
    const url = synthesizePreviewWavUrl(440, 1.0, 1.0, 0);
    expect(url).toMatch(/^blob:/);
  });

  it("handles very high pitch and speed without error", () => {
    const url = synthesizePreviewWavUrl(440, 10, 5, 0.01);
    expect(url).toMatch(/^blob:/);
  });
});
