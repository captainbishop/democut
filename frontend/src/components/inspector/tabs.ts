import type { ComponentType } from "react";
import {
  Bookmark,
  Captions,
  Frame,
  MousePointer2,
  Type,
  Volume2,
  Palette,
  SunMedium,
  Timer,
  ZoomIn,
  type LucideIcon,
} from "lucide-react";
import type { ProjectEDL } from "../../types/edl";
import CameraTab from "./CameraTab";
import CaptionsTab from "./CaptionsTab";
import CardsSection from "./CardsSection";
import ChaptersTab from "./ChaptersTab";
import CursorSection from "./CursorSection";
import FrameTab from "./FrameTab";
import LookTab from "./LookTab";
import PacingTab from "./PacingTab";
import SoundSection from "./SoundSection";
import ThemeTab from "./ThemeTab";
import type { InspectorTabProps } from "./types";

export interface InspectorTabSpec {
  id: string;
  label: string;
  icon: LucideIcon;
  Body: ComponentType<InspectorTabProps>;
  /** A number shown on the tab, such as how many zooms there are. */
  count?: (project: ProjectEDL) => number;
}

/**
 * The inspector's tabs, in the order the strip shows them. A new tab is one
 * entry here and one file for its body.
 */
export const INSPECTOR_TABS = [
  { id: "theme", label: "Theme", icon: Palette, Body: ThemeTab },
  { id: "sound", label: "Sound", icon: Volume2, Body: SoundSection },
  { id: "captions", label: "Captions", icon: Captions, Body: CaptionsTab },
  {
    id: "cards",
    label: "Cards",
    icon: Type,
    Body: CardsSection,
    count: (project: ProjectEDL) => project.cards?.length ?? 0,
  },
  { id: "look", label: "Look", icon: SunMedium, Body: LookTab },
  { id: "frame", label: "Frame", icon: Frame, Body: FrameTab },
  { id: "cursor", label: "Cursor", icon: MousePointer2, Body: CursorSection },
  {
    id: "camera",
    label: "Camera",
    icon: ZoomIn,
    Body: CameraTab,
    count: (project: ProjectEDL) => project.zoomKeyframes.length,
  },
  { id: "pacing", label: "Pacing", icon: Timer, Body: PacingTab },
  {
    id: "chapters",
    label: "Chapters",
    icon: Bookmark,
    Body: ChaptersTab,
    count: (project: ProjectEDL) => project.chapters.length,
  },
] as const satisfies readonly InspectorTabSpec[];

export type InspectorTabId = (typeof INSPECTOR_TABS)[number]["id"];

export const INSPECTOR_TAB_IDS = INSPECTOR_TABS.map((tab) => tab.id);
