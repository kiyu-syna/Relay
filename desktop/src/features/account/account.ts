export interface Account {
  /** False when this copy of Relay has no accounts at all: nothing about them is shown. */
  required: boolean;
  can_publish: boolean;
  signed_in: boolean;
  status?: "signed_out" | "trial" | "pro" | "expired" | "device_limit" | "offline";
  expires_at?: string | null;
  device_limit?: number;
  email?: string;
  plans?: { code: string; name: string; periods: number; price_vnd: number }[];
}

export const ACCOUNT_PATH = "/api/account";
