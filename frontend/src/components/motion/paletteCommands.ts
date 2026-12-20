import {
  Bookmark,
  Captions,
  Download,
  Folder,
  Frame,
  Home,
  Keyboard,
  Mic,
  Palette,
  Play,
  Redo2,
  SunMoon,
  Undo2,
  ZoomIn,
} from "lucide-react";
import type { VideoStyle } from "../../types/edl";
import { THEMES } from "../../engine/themes";
import { INSPECTOR_TABS } from "../inspector/tabs";
import type { PaletteCommand } from "./CommandPalette";

const ASPECT_RATIOS: Array<VideoStyle["aspectRatio"]> = ["16:9", "16:10", "4:3", "1:1", "9:16"];

export interface StudioCommandContext {
  isPlaying: boolean;
  canUndo: boolean;
  canRedo: boolean;
  captionsOn: boolean;
  appTheme: "dark" | "light";
  currentThemeId: string | null | undefined;
  aspectRatio: VideoStyle["aspectRatio"];
  onTogglePlay: () => void;
  onUndo: () => void;
  onRedo: () => void;
  onExport: () => void;
  onToggleCaptions: () => void;
  onShowTab: (tab: string) => void;
  onApplyTheme: (themeId: string) => void;
  onSetAspectRatio: (ratio: VideoStyle["aspectRatio"]) => void;
  onAddChapter: () => void;
  onAddZoom: () => void;
  onVoiceover: () => void;
  onHome: () => void;
  onToggleAppTheme: () => void;
  onShowShortcuts: () => void;
}

/** Every action the palette offers in the Studio, in the order it lists them. */
export function studioCommands(ctx: StudioCommandContext): PaletteCommand[] {
  return [
    {
      id: "play",
      group: "Playback",
      title: ctx.isPlaying ? "Pause" : "Play",
      keywords: "play pause stop start",
      shortcut: "Space",
      icon: Play,
      run: ctx.onTogglePlay,
    },
    {
      id: "captions",
      group: "Playback",
      title: ctx.captionsOn ? "Hide captions" : "Show captions",
      keywords: "toggle captions subtitles cc",
      shortcut: "S",
      icon: Captions,
      run: ctx.onToggleCaptions,
    },
    {
      id: "undo",
      group: "Edit",
      title: "Undo",
      shortcut: "Ctrl+Z",
      icon: Undo2,
      disabled: !ctx.canUndo,
      run: ctx.onUndo,
    },
    {
      id: "redo",
      group: "Edit",
      title: "Redo",
      shortcut: "Ctrl+Shift+Z",
      icon: Redo2,
      disabled: !ctx.canRedo,
      run: ctx.onRedo,
    },
    {
      id: "chapter",
      group: "Edit",
      title: "Add chapter at playhead",
      keywords: "title card marker",
      shortcut: "C",
      icon: Bookmark,
      run: ctx.onAddChapter,
    },
    {
      id: "zoom",
      group: "Edit",
      title: "Add zoom at playhead",
      keywords: "camera keyframe",
      shortcut: "Z",
      icon: ZoomIn,
      run: ctx.onAddZoom,
    },
    {
      id: "voiceover",
      group: "Edit",
      title: "Open Voiceover Studio",
      keywords: "narration record voice elevenlabs",
      shortcut: "V",
      icon: Mic,
      run: ctx.onVoiceover,
    },
    {
      id: "export",
      group: "Project",
      title: "Export",
      keywords: "render download mp4 gif",
      shortcut: "E",
      icon: Download,
      run: ctx.onExport,
    },
    {
      id: "home",
      group: "Project",
      title: "Open projects",
      keywords: "home back list recent",
      icon: Folder,
      run: ctx.onHome,
    },
    ...INSPECTOR_TABS.map(
      (tab): PaletteCommand => ({
        id: `tab-${tab.id}`,
        group: "Inspector",
        title: `Show ${tab.label}`,
        keywords: "tab panel inspector",
        icon: tab.icon,
        run: () => ctx.onShowTab(tab.id),
      }),
    ),
    ...THEMES.filter((theme) => theme.id !== ctx.currentThemeId).map(
      (theme): PaletteCommand => ({
        id: `theme-${theme.id}`,
        group: "Theme",
        title: `Apply theme: ${theme.label}`,
        keywords: theme.hint,
        icon: Palette,
        run: () => ctx.onApplyTheme(theme.id),
      }),
    ),
    ...ASPECT_RATIOS.filter((ratio) => ratio !== ctx.aspectRatio).map(
      (ratio): PaletteCommand => ({
        id: `ratio-${ratio}`,
        group: "Frame",
        title: `Set aspect ratio to ${ratio}`,
        keywords: "shape size widescreen square vertical",
        icon: Frame,
        run: () => ctx.onSetAspectRatio(ratio),
      }),
    ),
    ...appCommands(ctx),
  ];
}

interface AppCommandContext {
  appTheme: "dark" | "light";
  onToggleAppTheme: () => void;
  onShowShortcuts?: () => void;
}

function appCommands(ctx: AppCommandContext): PaletteCommand[] {
  const commands: PaletteCommand[] = [
    {
      id: "app-theme",
      group: "App",
      title: ctx.appTheme === "dark" ? "Switch to light mode" : "Switch to dark mode",
      keywords: "toggle theme dark light appearance",
      icon: SunMoon,
      run: ctx.onToggleAppTheme,
    },
  ];
  if (ctx.onShowShortcuts) {
    commands.push({
      id: "shortcuts",
      group: "App",
      title: "Show keyboard shortcuts",
      keywords: "keys help",
      shortcut: "?",
      icon: Keyboard,
      run: ctx.onShowShortcuts,
    });
  }
  return commands;
}

export interface HomeCommandContext extends AppCommandContext {
  hasProjects: boolean;
  onOpenProjects: () => void;
  onLoadSample: () => void;
}

/** The actions the palette offers on the home page. */
export function homeCommands(ctx: HomeCommandContext): PaletteCommand[] {
  return [
    {
      id: "projects",
      group: "Project",
      title: "Open projects",
      keywords: "list recent",
      icon: Folder,
      run: ctx.onOpenProjects,
    },
    {
      id: "sample",
      group: "Project",
      title: "Load the sample demo",
      keywords: "example try",
      icon: Home,
      run: ctx.onLoadSample,
    },
    ...appCommands(ctx),
  ];
}
