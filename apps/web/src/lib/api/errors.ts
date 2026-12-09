/** Error thrown by query/mutation helpers; mirrors the API's ErrorResponse envelope. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }

  static async fromResponse(response: Response, body?: unknown): Promise<ApiError> {
    let payload = body;
    if (payload === undefined) {
      try {
        payload = await response.clone().json();
      } catch {
        payload = undefined;
      }
    }
    const err = (payload as { error?: { code?: string; message?: string; details?: unknown } })
      ?.error;
    return new ApiError(
      response.status,
      err?.code ?? `HTTP_${response.status}`,
      err?.message ?? response.statusText ?? 'Request failed',
      err?.details,
    );
  }
}
