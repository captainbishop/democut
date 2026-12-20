import { useEffect, useMemo, useRef, type RefObject } from "react";
import type { ProjectEDL } from "../types/edl";
import { sourceToEditedTime, type PlaybackSpan } from "../engine/playback";
import {
  effectsAreOn,
  musicIsOn,
  musicUrl,
  outputDuration,
  projectSound,
  soundEngine,
  soundEventsFor,
  speechIntervals,
  voiceIsHeard,
  type SoundPlan,
} from "../engine/sound";

interface SoundPreviewOptions {
  project: ProjectEDL;
  videoRef: RefObject<HTMLVideoElement>;
  spans: PlaybackSpan[];
  isPlaying: boolean;
  /** The original recording plays as it was, with no sound design. */
  bypassEdits: boolean;
  /** The player's own mute button. */
  muted: boolean;
  /** The preview speed, 1 for normal playback. */
  speed: number;
}

/**
 * Plays the project's music and effects beside the preview video and applies
 * the voice level to it. Returns whether the voice is muted, which the
 * player folds into the video element's own mute.
 */
export function useSoundPreview({
  project,
  videoRef,
  spans,
  isPlaying,
  bypassEdits,
  muted,
  speed,
}: SoundPreviewOptions): { voiceMuted: boolean } {
  const sound = useMemo(() => projectSound(project), [project.sound]);
  const events = useMemo(
    () => soundEventsFor(project, spans),
    // The pointer track and cards are read from the project when present.
    [project, spans],
  );
  const intervals = useMemo(
    () =>
      project.source.hasAudio && voiceIsHeard(sound)
        ? speechIntervals(project.words, spans)
        : [],
    [project.source.hasAudio, project.words, sound, spans],
  );
  const plan = useMemo<SoundPlan | null>(
    () =>
      bypassEdits
        ? null
        : {
            sound,
            musicUrl: musicUrl(sound, project.projectId),
            musicIsUpload: sound.music.track === "upload",
            events,
            intervals,
            total: outputDuration(spans),
          },
    [bypassEdits, sound, project.projectId, events, intervals, spans],
  );

  const voiceVolume = bypassEdits ? 1 : sound.voice.volume;
  const spansRef = useRef(spans);
  const speedRef = useRef(speed);
  const voiceVolumeRef = useRef(voiceVolume);
  spansRef.current = spans;
  speedRef.current = speed;
  voiceVolumeRef.current = voiceVolume;

  useEffect(() => {
    soundEngine.setPlan(plan);
  }, [plan]);

  useEffect(() => {
    soundEngine.setSilenced(muted);
  }, [muted]);

  // Leaving the project or the studio stops whatever is sounding.
  useEffect(
    () => () => {
      soundEngine.setPlan(null);
      soundEngine.stopAudition();
    },
    [project.projectId],
  );

  useEffect(() => {
    const video = videoRef.current;
    if (video) soundEngine.applyVoice(video, voiceVolume);
  }, [videoRef, voiceVolume, project.source.mediaUrl]);

  // Browsers only let audio start from a click or a key press. The first
  // one after sound design is switched on gets the audio context ready.
  const wantsAudio =
    plan !== null && (musicIsOn(sound) || effectsAreOn(sound) || sound.voice.volume > 1);
  useEffect(() => {
    if (!wantsAudio) return;
    const unlock = () => {
      if (soundEngine.unlock()) {
        window.removeEventListener("pointerdown", unlock, true);
        window.removeEventListener("keydown", unlock, true);
      }
    };
    window.addEventListener("pointerdown", unlock, true);
    window.addEventListener("keydown", unlock, true);
    return () => {
      window.removeEventListener("pointerdown", unlock, true);
      window.removeEventListener("keydown", unlock, true);
    };
  }, [wantsAudio]);

  const hasPlan = plan !== null;
  useEffect(() => {
    if (!isPlaying || !hasPlan) {
      soundEngine.stop();
      return;
    }
    // Playback starts from a click or a key press, so audio may start here.
    if (!soundEngine.unlock()) return;
    let raf = 0;
    const follow = () => {
      const video = videoRef.current;
      // A voice above 100% needs the audio context, which may only now be running.
      if (video) soundEngine.applyVoice(video, voiceVolumeRef.current);
      if (!video || video.paused || video.ended) {
        soundEngine.stop();
      } else if (!video.seeking) {
        // The jump over a cut is a seek too, and the music plays through it.
        soundEngine.tick(
          sourceToEditedTime(video.currentTime, spansRef.current),
          speedRef.current,
        );
      }
      raf = requestAnimationFrame(follow);
    };
    raf = requestAnimationFrame(follow);
    return () => {
      cancelAnimationFrame(raf);
      soundEngine.stop();
    };
  }, [isPlaying, hasPlan, videoRef]);

  return { voiceMuted: !bypassEdits && sound.voice.muted };
}
