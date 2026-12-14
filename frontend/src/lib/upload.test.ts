import { describe, expect, it } from "vitest";

import { MAX_UPLOAD_BYTES } from "@/lib/config";
import { partitionUploadFiles, validateUploadFile } from "@/lib/upload";

function fileOf(name: string, size = 8): File {
  return new File([new Uint8Array(size)], name);
}

describe("validateUploadFile", () => {
  it("accepts every allowed extension", () => {
    for (const extension of [".pdf", ".docx", ".txt", ".md", ".csv", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".tiff"]) {
      expect(validateUploadFile(fileOf(`note${extension}`))).toBeNull();
    }
  });

  it("refuses another extension and names it", () => {
    expect(validateUploadFile(fileOf("archive.zip"))).toContain(".zip");
  });

  it("refuses a file with no extension", () => {
    expect(validateUploadFile(fileOf("README"))).toContain("without an extension");
  });

  it("refuses an empty file", () => {
    expect(validateUploadFile(fileOf("empty.txt", 0))).toBe("This file is empty.");
  });

  it("refuses a file over the limit", () => {
    const big = { name: "big.txt", size: MAX_UPLOAD_BYTES + 1 } as File;
    expect(validateUploadFile(big)).toContain("larger than 50 MB");
  });

  it("accepts a file exactly at the limit", () => {
    const exact = { name: "exact.txt", size: MAX_UPLOAD_BYTES } as File;
    expect(validateUploadFile(exact)).toBeNull();
  });
});

describe("partitionUploadFiles", () => {
  it("splits good files from refused ones with a reason", () => {
    const result = partitionUploadFiles([
      fileOf("good.txt"),
      fileOf("bad.exe"),
      fileOf("also-good.png"),
    ]);

    expect(result.accepted.map((file) => file.name)).toEqual([
      "good.txt",
      "also-good.png",
    ]);
    expect(result.rejected).toHaveLength(1);
    expect(result.rejected[0]?.file.name).toBe("bad.exe");
    expect(result.rejected[0]?.reason).toContain(".exe");
  });
});
