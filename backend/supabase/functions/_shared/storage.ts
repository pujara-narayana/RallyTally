import { AwsV4Signer } from "npm:aws4fetch@1.0.20";
import { env } from "./env.ts";

export const UPLOAD_LINK_SECONDS = 10 * 60;
export const VIEW_LINK_SECONDS = 15 * 60;

export interface StorageSettings {
  /** Where this code reaches storage. */
  endpoint: string;
  /** Where phones and browsers reach it. The same as `endpoint` on R2; different only in local tests. */
  publicEndpoint: string;
  bucket: string;
  accessKeyId: string;
  secretAccessKey: string;
}

export interface StoredFile {
  size: number;
  contentType: string;
}

/** Cloudflare R2, through its S3-compatible API. */
export class Storage {
  constructor(private readonly settings: StorageSettings) {}

  static fromEnv(): Storage {
    const endpoint = env("R2_ENDPOINT");
    return new Storage({
      endpoint,
      publicEndpoint: Deno.env.get("R2_PUBLIC_ENDPOINT") ?? endpoint,
      bucket: env("R2_BUCKET"),
      accessKeyId: env("R2_ACCESS_KEY_ID"),
      secretAccessKey: env("R2_SECRET_ACCESS_KEY"),
    });
  }

  /** The signature covers type and size, so the link cannot be used for a different kind of file. */
  uploadLink(key: string, contentType: string, size: number): Promise<string> {
    return this.link("PUT", key, UPLOAD_LINK_SECONDS, { "content-type": contentType, "content-length": String(size) });
  }

  viewLink(key: string): Promise<string> {
    return this.link("GET", key, VIEW_LINK_SECONDS);
  }

  async find(key: string): Promise<StoredFile | null> {
    const response = await this.send("HEAD", key);
    if (response.status === 404) return null;
    if (!response.ok) throw new Error(`storage check failed: ${response.status}`);
    return {
      size: Number(response.headers.get("content-length")),
      contentType: response.headers.get("content-type") ?? "",
    };
  }

  /** Deleting a file that is already gone counts as success. */
  async remove(key: string): Promise<void> {
    const response = await this.send("DELETE", key);
    await response.body?.cancel();
    if (!response.ok && response.status !== 404) throw new Error(`storage delete failed: ${response.status}`);
  }

  private url(base: string, key: string): URL {
    return new URL(`${base}/${this.settings.bucket}/${key}`);
  }

  private signer(method: string, url: URL, headers: Record<string, string>, signQuery: boolean): AwsV4Signer {
    const { accessKeyId, secretAccessKey } = this.settings;
    return new AwsV4Signer({
      method,
      url: url.toString(),
      headers,
      accessKeyId,
      secretAccessKey,
      service: "s3",
      region: "auto",
      signQuery,
      allHeaders: true,
    });
  }

  private async link(
    method: string,
    key: string,
    seconds: number,
    headers: Record<string, string> = {},
  ): Promise<string> {
    const url = this.url(this.settings.publicEndpoint, key);
    url.searchParams.set("X-Amz-Expires", String(seconds));
    return (await this.signer(method, url, headers, true).sign()).url.toString();
  }

  private async send(method: string, key: string): Promise<Response> {
    const signed = await this.signer(method, this.url(this.settings.endpoint, key), {}, false).sign();
    return fetch(signed.url, { method, headers: signed.headers });
  }
}
