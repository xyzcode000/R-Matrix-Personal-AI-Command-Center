/**
 * Time handling for an app that stores UTC and shows Indian time.
 *
 * Rule from the API contract: a timestamp without a timezone designator is
 * UTC. Some endpoints send `...Z`, some send `2026-12-15T09:00:00`; both mean
 * the same instant rule, so the parse below adds `Z` when no zone is present.
 */

export const IST_TIME_ZONE = "Asia/Kolkata";

const NO_ZONE = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;

/** Parse an API timestamp. No zone means UTC. Invalid input returns null. */
export function parseApiTimestamp(value: string | null | undefined): Date | null {
  if (!value) return null;
  const trimmed = value.trim();
  if (trimmed === "") return null;
  const candidate = NO_ZONE.test(trimmed)
    ? `${trimmed.replace(" ", "T")}Z`
    : trimmed;
  const date = new Date(candidate);
  return Number.isNaN(date.getTime()) ? null : date;
}

const dateTimeFormatter = new Intl.DateTimeFormat("en-IN", {
  timeZone: IST_TIME_ZONE,
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: true,
});

const dateFormatter = new Intl.DateTimeFormat("en-IN", {
  timeZone: IST_TIME_ZONE,
  day: "2-digit",
  month: "short",
  year: "numeric",
});

const timeFormatter = new Intl.DateTimeFormat("en-IN", {
  timeZone: IST_TIME_ZONE,
  hour: "2-digit",
  minute: "2-digit",
  hour12: true,
});

function formatWith(formatter: Intl.DateTimeFormat, date: Date): string {
  // en-IN puts a comma between date and time; drop it and keep one space.
  return formatter.format(date).replace(/,/g, " ").replace(/\s+/g, " ").trim();
}

/** "15 Dec 2026 02:30 pm" in IST. An `*_ist` string from the API is preferred. */
export function formatIstDateTime(value: string | Date | null | undefined): string {
  const date = value instanceof Date ? value : parseApiTimestamp(value);
  if (!date) return "—";
  return formatWith(dateTimeFormatter, date);
}

export function formatIstDate(value: string | Date | null | undefined): string {
  const date = value instanceof Date ? value : parseApiTimestamp(value);
  if (!date) return "—";
  return formatWith(dateFormatter, date);
}

export function formatIstTime(value: string | Date | null | undefined): string {
  const date = value instanceof Date ? value : parseApiTimestamp(value);
  if (!date) return "—";
  return formatWith(timeFormatter, date);
}

/** Prefer the API's ready-made IST string when it sends one. */
export function istOrFormat(
  readyMade: string | null | undefined,
  value: string | Date | null | undefined,
): string {
  if (readyMade && readyMade.trim() !== "") return readyMade;
  return formatIstDateTime(value);
}

const istParts = new Intl.DateTimeFormat("en-CA", {
  timeZone: IST_TIME_ZONE,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

/**
 * The IST wall-clock time as the API wants it for a due or reminder time:
 * "YYYY-MM-DD HH:MM".
 */
export function toIstInputValue(value: string | Date | null | undefined): string {
  const date = value instanceof Date ? value : parseApiTimestamp(value);
  if (!date) return "";
  const parts = istParts.formatToParts(date);
  const get = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((part) => part.type === type)?.value ?? "";
  const hour = get("hour") === "24" ? "00" : get("hour");
  return `${get("year")}-${get("month")}-${get("day")} ${hour}:${get("minute")}`;
}

/**
 * A `<input type="datetime-local">` value ("YYYY-MM-DDTHH:MM") is already IST
 * wall time, so it is sent as-is with a space instead of the `T`.
 */
export function inputValueToApi(value: string): string {
  const trimmed = value.trim();
  if (trimmed === "") return "";
  return trimmed.replace("T", " ").slice(0, 16);
}

/** The IST date, as a `datetime-local` input expects it. */
export function toIstInputLocal(value: string | Date | null | undefined): string {
  return toIstInputValue(value).replace(" ", "T");
}

/** Whole hours and minutes between now and a future time, for "in 3 hours". */
export function describeUntil(target: Date, now: Date = new Date()): string {
  const minutes = Math.round((target.getTime() - now.getTime()) / 60_000);
  const past = minutes < 0;
  const absolute = Math.abs(minutes);
  const days = Math.floor(absolute / 1440);
  const hours = Math.floor((absolute % 1440) / 60);
  const rest = absolute % 60;

  let value: string;
  if (days > 0) value = `${days} day${days === 1 ? "" : "s"}`;
  else if (hours > 0) value = `${hours} hour${hours === 1 ? "" : "s"}`;
  else value = `${rest} minute${rest === 1 ? "" : "s"}`;

  return past ? `${value} ago` : `in ${value}`;
}

/** Greeting by IST time of day. */
export function greetingForIstTime(now: Date = new Date()): string {
  const hour = Number(
    new Intl.DateTimeFormat("en-GB", {
      timeZone: IST_TIME_ZONE,
      hour: "2-digit",
      hour12: false,
    }).format(now),
  );
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}
