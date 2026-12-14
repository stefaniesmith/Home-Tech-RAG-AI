import { deviceIcons, resolveDeviceIcon } from "./deviceIcons";

export function DeviceIcon({
  icon,
  category,
}: {
  icon?: string | null;
  category?: string;
}) {
  const Icon = deviceIcons[resolveDeviceIcon(icon, category)].component;
  return <Icon size={22} strokeWidth={1.7} aria-hidden="true" />;
}
