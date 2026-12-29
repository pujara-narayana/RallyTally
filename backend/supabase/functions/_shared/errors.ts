/** An error the app can act on: a short stable code and an HTTP status. */
export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string) {
    super(code);
  }
}

/** Turn a database error into an ApiError. Codes like PT403 come from private.fail() in the migrations. */
export function fromDatabase(error: { code?: string; message: string }): Error {
  const status = /^PT(\d{3})$/.exec(error.code ?? "")?.[1];
  if (status) return new ApiError(Number(status), error.message);
  // 22xxx: badly formed value. 23xxx: breaks a table rule.
  if (/^2[23]/.test(error.code ?? "")) return new ApiError(400, "invalid_request");
  return new Error(`database error ${error.code}: ${error.message}`);
}
