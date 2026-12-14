import { DEVICE_ICON_IDS } from "../../lib/deviceConstants";
import type { DeviceIconId } from "../../lib/types";
export type { DeviceIconId } from "../../lib/types";
import {
  AirVent,
  Blender,
  Coffee,
  Fan,
  Heater,
  Laptop,
  Microwave,
  Plug,
  Printer,
  Refrigerator,
  RobotVacuum,
  Router,
  Smartphone,
  TvMinimal,
  WashingMachine,
  type LucideIcon,
} from "lucide-react";

export const deviceIcons = {
  "tv-minimal": { label: "TV", component: TvMinimal },
  microwave: { label: "Microwave", component: Microwave },
  refrigerator: { label: "Refrigerator", component: Refrigerator },
  blender: { label: "Blender", component: Blender },
  "robot-vacuum": { label: "Robot vacuum", component: RobotVacuum },
  "washing-machine": { label: "Washing machine", component: WashingMachine },
  "air-vent": { label: "Air conditioner", component: AirVent },
  heater: { label: "Heater", component: Heater },
  fan: { label: "Fan", component: Fan },
  coffee: { label: "Coffee maker", component: Coffee },
  router: { label: "Router", component: Router },
  laptop: { label: "Computer", component: Laptop },
  printer: { label: "Printer", component: Printer },
  smartphone: { label: "Phone", component: Smartphone },
  plug: { label: "Other device", component: Plug },
} satisfies Record<DeviceIconId, { label: string; component: LucideIcon }>;

export function isDeviceIconId(value: string): value is DeviceIconId {
  return DEVICE_ICON_IDS.some((id) => id === value);
}

export function defaultDeviceIcon(category?: string): DeviceIconId {
  switch (category) {
    case "Kitchen appliances":
      return "microwave";
    case "Laundry appliances":
      return "washing-machine";
    case "Home electronics":
      return "tv-minimal";
    case "Heating and cooling":
      return "air-vent";
    default:
      return "plug";
  }
}
export function resolveDeviceIcon(
  icon?: string | null,
  category?: string,
): DeviceIconId {
  return icon && isDeviceIconId(icon) ? icon : defaultDeviceIcon(category);
}
