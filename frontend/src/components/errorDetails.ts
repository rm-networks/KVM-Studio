import type { ApiError } from "../api/client";
import { APP_NAME } from "../brand";

// Known once the server has answered: with the first screen.
let version = "";

export function setAppVersion(found: string): void {
  version = found;
}

const SECRETS: [RegExp, string][] = [
  // "password=...", '"token": "..."', "csrf_token: ..."
  [
    /([\w-]*(?:password|passwd|secret|token|ticket|cookie)["']?\s*[=:]\s*)("[^"]*"|'[^']*'|\S+)/gi,
    "$1***",
  ],
  [/\b(Bearer|Basic|PVEAPIToken|Authorization:)([= ]+)\S+(?: \S+={0,2}$)?/gim, "$1$2***"],
  // https://user:password@host
  [/(\w+:\/\/)[^\s/@]+@/g, "$1***@"],
];

/** A message without the passwords and tokens a tool may have written in it. */
export function withoutSecrets(text: string): string {
  return SECRETS.reduce((clean, [found, mask]) => clean.replace(found, mask), text);
}

/** What to send to who can help: the operation, the messages and the version. */
export function errorDetails(operation: string, text: string, error: ApiError): string {
  return withoutSecrets(
    [`${APP_NAME} ${version}`.trim(), operation, `${text} (${error.code})`, error.detail]
      .filter(Boolean)
      .join("\n"),
  );
}
