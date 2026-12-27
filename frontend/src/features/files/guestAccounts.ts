/** An account of the system inside a VM, which ESXi asks for. */
export interface GuestAccount {
  user: string;
  password: string;
}

// Asked once per VM while the window is open: kept in the memory of the page, nowhere else.
const known = new Map<string, GuestAccount>();

export const guestAccount = (vm: string | undefined): GuestAccount =>
  (vm !== undefined && known.get(vm)) || { user: "", password: "" };

export const keepGuestAccount = (vm: string, account: GuestAccount) => void known.set(vm, account);
