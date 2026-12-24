"""End-to-end strictly causal video prediction pipeline wiring perception, simulator, and APUS-Reflex."""

from __future__ import annotations

import base64
import io
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from ..client.reflex import ReflexClient, ReflexError, encode_image_data_url
from .base import FrameObservation, LockSnapshot, PredictionReport, SimulatorSnapshot, WorldSimulator
from .coreml_detector import RouletteObjectDetector, get_shared_coreml_detector
from .roulette import EUROPEAN_WHEEL, RouletteParams, RouletteSimulator, pocket_label
from .video_io import DecodedVideo, analyze_audio_track, read_video
from .view_normalizer import DualEllipseGeometry, RouletteFrameTracker, ViewNormalizer


def _encode_preview_jpg(img: Image.Image, max_edge: int = 420, quality: int = 74) -> str:
    im = img.convert("RGB")
    w, h = im.size
    if max(w, h) > max_edge:
        ratio = max_edge / float(max(w, h))
        im = im.resize((max(2, int(w * ratio)), max(2, int(h * ratio))), Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _draw_dashed_polyline(
    draw: ImageDraw.ImageDraw,
    pts: list[tuple[float, float]],
    *,
    fill: tuple[int, int, int],
    width: int = 2,
    dash_stride: int = 2,
) -> None:
    """Draw a clean dashed polyline on PIL ImageDraw by alternating segment visibility."""
    for i in range(0, len(pts) - 1, dash_stride):
        draw.line([pts[i], pts[i + 1]], fill=fill, width=width)


def _annotate_keyframe(
    img: Image.Image,
    geom: DualEllipseGeometry,
    snap: SimulatorSnapshot,
) -> Image.Image:
    out = img.copy().convert("RGB")
    draw = ImageDraw.Draw(out)
    # 1. Dashed outer ball-track & inner rotor fitting ellipses so users immediately see alignment
    outer_pts = [geom.outer_track.polar_to_image(2.0 * 3.14159265 * k / 64.0, 1.0) for k in range(65)]
    inner_pts = [geom.inner_rotor.polar_to_image(2.0 * 3.14159265 * k / 56.0, 1.0) for k in range(57)]
    _draw_dashed_polyline(draw, outer_pts, fill=(56, 189, 248), width=2, dash_stride=2)
    _draw_dashed_polyline(draw, inner_pts, fill=(52, 211, 153), width=2, dash_stride=2)

    # 2. Dashed predicted future ball trajectory arc & drop-point crosshair projected into camera view
    if snap.predicted_path_angles and len(snap.predicted_path_angles) >= 2:
        r_arc = (
            snap.ball_radius_norm
            if (snap.ball_radius_norm and 0.65 <= snap.ball_radius_norm <= 1.12)
            else 0.96
        )
        arc_pts = [geom.outer_track.polar_to_image(ang, r_arc) for ang in snap.predicted_path_angles]
        arc_col = (249, 115, 22) if snap.locked else (250, 204, 21)
        _draw_dashed_polyline(draw, arc_pts, fill=arc_col, width=3, dash_stride=2)
    if snap.predicted_drop_angle_rad is not None:
        dx, dy = geom.outer_track.polar_to_image(snap.predicted_drop_angle_rad, 0.92)
        drop_col = (239, 68, 68) if snap.locked else (250, 204, 21)
        draw.line([(dx - 7, dy - 7), (dx + 7, dy + 7)], fill=drop_col, width=3)
        draw.line([(dx - 7, dy + 7), (dx + 7, dy - 7)], fill=drop_col, width=3)
        draw.ellipse([dx - 10, dy - 10, dx + 10, dy + 10], outline=drop_col, width=2)

    # 3. Live tracked ball (orange target) & green `0` reference pocket (emerald target)
    if snap.ball_xy:
        bx, by = snap.ball_xy
        draw.ellipse([bx - 8, by - 8, bx + 8, by + 8], outline=(249, 115, 22), width=3)
        draw.ellipse([bx - 2, by - 2, bx + 2, by + 2], fill=(255, 255, 255))
    if snap.rotor_zero_xy:
        rx, ry = snap.rotor_zero_xy
        draw.ellipse([rx - 7, ry - 7, rx + 7, ry + 7], outline=(34, 197, 94), width=3)
    return out


class VideoPredictionPipeline:
    """Strictly causal orchestrator connecting video/audio IO, ViewNormalizer, WorldSimulator, and Reflex."""

    def __init__(
        self,
        *,
        simulator: WorldSimulator | None = None,
        normalizer: ViewNormalizer | None = None,
        reflex_client: ReflexClient | None = None,
        use_reflex: bool = False,
        calibration_frames: int = 18,
        tracker_mode: str = "auto",
        detector: RouletteObjectDetector | None = None,
        coreml_model_path: str | Path | None = None,
    ):
        self.simulator: WorldSimulator = simulator if simulator is not None else RouletteSimulator()
        self.normalizer = normalizer if normalizer is not None else ViewNormalizer()
        self.reflex_client = reflex_client
        self.use_reflex = bool(use_reflex and reflex_client is not None)
        self.calibration_frames = max(6, calibration_frames)
        self.tracker_mode = tracker_mode.strip().lower()
        self.detector = detector
        self.coreml_model_path = coreml_model_path

    def _resolve_tracker_options(self) -> tuple[RouletteObjectDetector | None, bool]:
        """Return `(coreml_detector, use_vision_scheme_b)` for the selected `tracker_mode`."""
        if self.tracker_mode == "classic":
            return None, False
        if self.tracker_mode == "vision":
            return None, True
        if self.detector is not None:
            if self.detector.available:
                return self.detector, False
        if self.tracker_mode in ("auto", "coreml"):
            det = get_shared_coreml_detector(self.coreml_model_path)
            if det is not None:
                return det, False
        # In auto mode without a CoreML .mlpackage installed, default to Scheme B (native Apple Vision zero-shot)
        if self.tracker_mode == "auto":
            return None, True
        return None, False

    def _query_reflex_lock_gate(
        self,
        frame: Image.Image,
        geom: DualEllipseGeometry,
        snap: SimulatorSnapshot,
        reflex_log: list[dict[str, Any]],
    ) -> float | None:
        if not self.use_reflex or self.reflex_client is None:
            return None
        annotated = _annotate_keyframe(frame, geom, snap)
        state = {
            "task": "Verify whether this roulette wheel camera view is clean and ready to lock a countdown prediction.",
            "timestamp_s": round(snap.t, 2),
            "ball_rev_s": round(snap.ball_rev_s, 3),
            "rotor_rev_s": round(snap.rotor_rev_s, 3),
            "fit_rmse_rad": round(snap.fit_rmse_rad, 4),
            "estimated_drop_in_s": round(snap.estimated_drop_in_s or 0.0, 2),
            "top5_candidates": [o.label for o in snap.top5],
            "audio_rms": round(snap.audio_rms, 3),
            "camera_elevation_deg": round(geom.outer_track.tilt_deg, 1),
        }
        questions = {
            "phase": {
                "type": "choice",
                "instructions": "Select the current visual stage of the roulette spin.",
                "criteria": {
                    "waiting": "Ball has not been launched yet or table is idle",
                    "spinning_on_track": "Wheel is clearly visible and the ball is spinning on the outer track",
                    "dropping": "Ball has dropped off the outer track into the deflectors or pockets",
                    "settled": "Ball has stopped resting inside a numbered pocket",
                    "occluded": "Camera transition flash, cut blur, or dealer hand obscures the wheel",
                },
            },
            "lock_ready": {
                "type": "noul",
                "instructions": "Is the roulette wheel clearly visible without transition flash or hand occlusion so a countdown prediction can be locked now?",
            },
        }
        try:
            resp = self.reflex_client.ask(
                state=state,
                questions=questions,
                images=[encode_image_data_url(annotated, max_edge=768, jpeg_quality=76)],
            )
            phase_choice, phase_conf, _ = resp.choice("phase")
            lock_p = resp.prob("lock_ready")
            if phase_choice == "occluded":
                lock_p = min(lock_p, 0.25)
            reflex_log.append(
                {
                    "checkpoint": "pre_lock_gate",
                    "t": round(snap.t, 3),
                    "phase": phase_choice,
                    "phase_conf": round(phase_conf, 3),
                    "lock_ready_prob": round(lock_p, 4),
                    "latency_ms": round(resp.latency_ms, 1),
                    "model": resp.model,
                }
            )
            return lock_p
        except (ReflexError, Exception) as exc:
            reflex_log.append(
                {
                    "checkpoint": "pre_lock_gate",
                    "t": round(snap.t, 3),
                    "error": str(exc)[:140],
                }
            )
            return None

    def _query_reflex_settled_outcome(
        self,
        frame: Image.Image,
        reflex_log: list[dict[str, Any]],
    ) -> str | None:
        if not self.use_reflex or self.reflex_client is None:
            return None
        criteria: dict[str, str] = {"UNKNOWN": "Ball pocket number cannot be read clearly"}
        for num in EUROPEAN_WHEEL:
            criteria[str(num)] = f"Ball is resting inside pocket {pocket_label(num)}"
        questions = {
            "settled_pocket": {
                "type": "choice",
                "instructions": "Read which numbered pocket the white roulette ball has stopped in. Choose UNKNOWN if not clearly legible.",
                "criteria": criteria,
            }
        }
        try:
            resp = self.reflex_client.ask(
                state={"task": "Read final settled European roulette pocket number from the end frame."},
                questions=questions,
                images=[encode_image_data_url(frame, max_edge=1024, jpeg_quality=82)],
            )
            chosen, conf, _ = resp.choice("settled_pocket")
            reflex_log.append(
                {
                    "checkpoint": "settled_outcome_read",
                    "choice": chosen,
                    "confidence": round(conf, 4),
                    "latency_ms": round(resp.latency_ms, 1),
                    "model": resp.model,
                }
            )
            if chosen != "UNKNOWN" and conf >= 0.20:
                return chosen
            return None
        except (ReflexError, Exception) as exc:
            reflex_log.append({"checkpoint": "settled_outcome_read", "error": str(exc)[:140]})
            return None

    def run_decoded(
        self,
        video: DecodedVideo,
        *,
        source_label: str | None = None,
        actual_outcome_hint: str | None = None,
        actual_drop_t_hint: float | None = None,
        include_preview_frames: bool = False,
        max_preview_frames: int = 45,
    ) -> tuple[PredictionReport, list[dict[str, Any]]]:
        """Run strict causal frame-by-frame simulation on a decoded video.

        Returns `(PredictionReport, optional_preview_frames)` where preview frames are base64
        JPEGs for browser playback when no native MP4 file is served (e.g. synthetic presets).
        """
        t0 = time.perf_counter()
        self.simulator.reset()
        frames = video.frames
        if not frames:
            raise ValueError("Decoded video contains zero frames")

        times = [t for t, _ in frames]
        audio_feats = analyze_audio_track(video.audio_pcm, video.audio_rate, times)

        # Strictly causal initial calibration using only the initial window (never future frames!)
        init_n = min(len(frames), self.calibration_frames)
        geom = self.normalizer.calibrate_from_window([img for _, img in frames[:init_n]])
        active_detector, use_vision = self._resolve_tracker_options()
        tracker = RouletteFrameTracker(geom, detector=active_detector, use_vision=use_vision)

        timeline: list[SimulatorSnapshot] = []
        scene_cuts: list[float] = []
        reflex_calls: list[dict[str, Any]] = []
        recal_buffer: list[tuple[int, float, Image.Image, Any]] = []
        recal_active = False
        last_reflex_gate_t = -1e9
        cached_reflex_prob: float | None = None
        last_geom = geom
        last_auto_recal_idx = 0

        for idx, (t, img) in enumerate(frames):
            afeat = audio_feats[idx] if idx < len(audio_feats) else None

            # If initial frames were idle or dealer-hand occluded (common at start of real casino videos),
            # re-calibrate causally on a fresh 18-frame window once spin motion appears.
            if (
                not recal_active
                and self.simulator.locked_snapshot() is None
                and isinstance(self.simulator, RouletteSimulator)
                and idx >= last_auto_recal_idx + 45
                and len(self.simulator._ball_pts) < 4
                and idx >= 18
            ):
                new_geom = self.normalizer.calibrate_from_window([f[1] for f in frames[idx - 18 : idx]])
                tracker.update_geometry(new_geom)
                last_geom = new_geom
                last_auto_recal_idx = idx

            if recal_active:
                recal_buffer.append((idx, t, img, afeat))
                # Pause tracking while accumulating post-cut calibration frames (never feed stale geometry!)
                empty_obs = FrameObservation(
                    t=t,
                    frame_index=idx,
                    audio_rms=afeat.rms if afeat else 0.0,
                    audio_hf_ratio=afeat.hf_ratio if afeat else 0.0,
                    audio_impulse=afeat.impulse if afeat else 0.0,
                    audio_cadence_hz=afeat.cadence_hz if afeat else 0.0,
                    scene_cut=False,
                    geom_confidence=last_geom.confidence,
                )
                if len(recal_buffer) >= min(12, self.calibration_frames):
                    new_geom = self.normalizer.calibrate_from_window([item[2] for item in recal_buffer])
                    tracker.update_geometry(new_geom)
                    last_geom = new_geom
                    recal_active = False
                    # Replay buffered post-cut frames causally with the newly calibrated geometry!
                    last_snap: SimulatorSnapshot | None = None
                    for r_idx, r_t, r_img, r_af in recal_buffer:
                        r_obs = tracker.observe_frame(r_t, r_idx, r_img, audio=r_af)
                        # Suppress repeated cut flag on replay
                        if r_obs.scene_cut:
                            r_obs = FrameObservation(
                                t=r_obs.t,
                                frame_index=r_obs.frame_index,
                                ball_angle=r_obs.ball_angle,
                                ball_radius_norm=r_obs.ball_radius_norm,
                                ball_confidence=r_obs.ball_confidence,
                                rotor_angle=r_obs.rotor_angle,
                                rotor_confidence=r_obs.rotor_confidence,
                                audio_rms=r_obs.audio_rms,
                                audio_hf_ratio=r_obs.audio_hf_ratio,
                                audio_impulse=r_obs.audio_impulse,
                                audio_cadence_hz=r_obs.audio_cadence_hz,
                                scene_cut=False,
                                geom_confidence=r_obs.geom_confidence,
                                ball_xy=r_obs.ball_xy,
                                rotor_zero_xy=r_obs.rotor_zero_xy,
                            )
                        last_snap = self.simulator.step(r_obs)
                    recal_buffer = []
                    if last_snap is not None:
                        timeline.append(last_snap)
                        continue
                timeline.append(self.simulator.step(empty_obs))
                continue

            obs = tracker.observe_frame(t, idx, img, audio=afeat)
            last_geom = tracker.geometry
            if obs.scene_cut:
                scene_cuts.append(t)
                recal_active = True
                recal_buffer = [(idx, t, img, afeat)]
                timeline.append(self.simulator.step(obs))
                continue

            # When Reflex gating is enabled, hold lock until Reflex confirms clean view!
            # First step with `reflex_lock_prob=0.0` (cannot lock prematurely) if gate hasn't passed yet,
            # then query Reflex the instant physics are ready and re-commit lock on the same causal frame.
            if self.use_reflex and self.simulator.locked_snapshot() is None:
                tentative = self.simulator.step(obs, reflex_lock_prob=0.0)
                if (
                    isinstance(self.simulator, RouletteSimulator)
                    and not recal_active
                    and self.simulator.is_physically_ready_for_lock(t, scene_cut=obs.scene_cut)
                    and (t - last_reflex_gate_t) >= 0.45
                ):
                    cached_reflex_prob = self._query_reflex_lock_gate(img, last_geom, tentative, reflex_calls)
                    last_reflex_gate_t = t
                    if cached_reflex_prob is not None and cached_reflex_prob >= 0.45:
                        # Re-evaluate lock commit on this exact causal observation without duplicating points
                        probs_l, v_l, t_rem_l, _ = self.simulator._predict_distribution(t)
                        top5_l, s3_l, s3p_l, s5_l, s5p_l = self.simulator._rank_outcomes_and_sectors(probs_l)
                        if t_rem_l is not None:
                            self.simulator._locked = LockSnapshot(
                                t_lock=t,
                                frame_index=idx,
                                lead_seconds=t_rem_l,
                                primary_outcome=top5_l[0],
                                top5=top5_l,
                                sector_top3=s3_l,
                                sector_top3_prob=s3p_l,
                                sector_top5=s5_l,
                                sector_top5_prob=s5p_l,
                                ball_rev_s=v_l / (2.0 * 3.141592653589793),
                                rotor_rev_s=abs(self.simulator._fitted_omega_r) / (2.0 * 3.141592653589793),
                                fit_rmse_rad=self.simulator._fitted_ball_rmse,
                                reflex_lock_prob=cached_reflex_prob,
                                params_snapshot=self.simulator.current_params(),
                            )
                            tentative = SimulatorSnapshot(
                                t=tentative.t,
                                frame_index=tentative.frame_index,
                                phase="locked",
                                progress_pct=100.0,
                                ball_rev_s=tentative.ball_rev_s,
                                rotor_rev_s=tentative.rotor_rev_s,
                                fit_rmse_rad=tentative.fit_rmse_rad,
                                estimated_drop_in_s=t_rem_l,
                                lock_ready=True,
                                locked=True,
                                top5=top5_l,
                                sector_top3=s3_l,
                                sector_top3_prob=s3p_l,
                                sector_top5=s5_l,
                                sector_top5_prob=s5p_l,
                                params=self.simulator.current_params(),
                                ball_xy=tentative.ball_xy,
                                rotor_zero_xy=tentative.rotor_zero_xy,
                                audio_rms=tentative.audio_rms,
                                audio_impulse=tentative.audio_impulse,
                                scene_cut=tentative.scene_cut,
                                note=f"已提前 {t_rem_l:.1f}s 锁定 -> 主选 {top5_l[0].label}",
                                ball_angle_rad=tentative.ball_angle_rad,
                                ball_radius_norm=tentative.ball_radius_norm,
                                rotor_angle_rad=tentative.rotor_angle_rad,
                                predicted_drop_angle_rad=tentative.predicted_drop_angle_rad,
                                predicted_landing_angle_rad=tentative.predicted_landing_angle_rad,
                                predicted_path_angles=tentative.predicted_path_angles,
                                pre_lock_alert=False,
                                converged=True,
                                lock_block_reason="",
                                tracker_backend=tentative.tracker_backend,
                            )
                snap = tentative
            else:
                snap = self.simulator.step(obs)
            timeline.append(snap)

        locked: LockSnapshot | None = self.simulator.locked_snapshot()

        # Post-settle outcome resolution (STRICTLY AFTER all causal prediction frames!)
        actual_outcome: str | None = (
            str(actual_outcome_hint).strip() if actual_outcome_hint is not None else None
        )
        if actual_outcome is None and self.use_reflex:
            actual_outcome = self._query_reflex_settled_outcome(frames[-1][1], reflex_calls)

        hit_top1: bool | None = None
        hit_top3: bool | None = None
        hit_top5: bool | None = None
        hit_sector3: bool | None = None
        hit_sector5: bool | None = None

        if locked is not None and actual_outcome is not None:
            norm_act = actual_outcome.split()[0]
            ranked_ids = [o.outcome_id for o in locked.top5]
            hit_top1 = ranked_ids[:1] == [norm_act]
            hit_top3 = norm_act in ranked_ids[:3]
            hit_top5 = norm_act in ranked_ids[:5]
            hit_sector3 = norm_act in locked.sector_top3
            hit_sector5 = norm_act in locked.sector_top5

        calibrated_params = (
            self.simulator.calibrate_from_outcome(actual_outcome)
            if actual_outcome is not None
            else self.simulator.current_params()
        )

        drop_t = actual_drop_t_hint
        if drop_t is None and isinstance(self.simulator, RouletteSimulator):
            drop_t = self.simulator._drop_detected_t
        actual_lead_s = (
            round(drop_t - locked.t_lock, 2) if (locked is not None and drop_t is not None) else None
        )

        previews: list[dict[str, Any]] = []
        if include_preview_frames and frames:
            step = max(1, len(frames) // max(1, max_preview_frames))
            for k in range(0, len(frames), step):
                t_f, im_f = frames[k]
                previews.append({"t": round(t_f, 3), "frame_index": k, "data_url": _encode_preview_jpg(im_f)})

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        report = PredictionReport(
            scene_id=self.simulator.scene_id,
            source_label=source_label or Path(video.meta.path).name,
            duration_s=video.meta.duration_s,
            fps=video.meta.fps,
            frame_count=video.meta.frame_count,
            width=video.meta.width,
            height=video.meta.height,
            has_audio=video.meta.has_audio,
            geometry=last_geom.to_dict(),
            scene_cuts=scene_cuts,
            locked_prediction=locked,
            actual_outcome=actual_outcome,
            hit_top1=hit_top1,
            hit_top3=hit_top3,
            hit_top5=hit_top5,
            hit_sector3=hit_sector3,
            hit_sector5=hit_sector5,
            actual_drop_t=drop_t,
            actual_lead_s=actual_lead_s,
            reflex_calls=reflex_calls,
            calibrated_params=calibrated_params,
            timeline=timeline,
            elapsed_ms=elapsed_ms,
        )
        return report, previews

    def run_file(
        self,
        video_path: str | Path,
        *,
        crop_box: tuple[float, float, float, float] | None = None,
        max_edge: int = 512,
        target_fps: float = 30.0,
        actual_outcome_hint: str | None = None,
        actual_drop_t_hint: float | None = None,
        include_preview_frames: bool = False,
    ) -> tuple[PredictionReport, list[dict[str, Any]]]:
        decoded = read_video(
            video_path,
            max_edge=max_edge,
            target_fps=target_fps,
            crop_box=crop_box,
        )
        return self.run_decoded(
            decoded,
            source_label=Path(video_path).name,
            actual_outcome_hint=actual_outcome_hint,
            actual_drop_t_hint=actual_drop_t_hint,
            include_preview_frames=include_preview_frames,
        )


def run_multi_angle_benchmark(
    *,
    spins_per_angle: int = 8,
    angles: tuple[str, ...] = ("overhead_90", "oblique_45", "steep_30", "camera_cut"),
    base_params: RouletteParams | None = None,
    bounce_std: float = 1.05,
) -> dict[str, Any]:
    """Fixed-baseline causal benchmark across multiple camera angles.

    Compares:
    - Random uniform baseline (Top-1: 2.7%, Top-3: 8.1%, Top-5: 13.5%)
    - Fixed-parameter simulator (no online parameter fitting)
    - Online-fitted world simulator (causal parameter assimilation + dual-ellipse normalizer)
    """
    from .synthetic import generate_synthetic_spin

    p_true = base_params if base_params is not None else RouletteParams(bounce_std_pockets=bounce_std)
    per_angle: dict[str, Any] = {}
    totals = {
        "fixed_locked": 0,
        "fixed_top3": 0,
        "fixed_top5": 0,
        "online_locked": 0,
        "online_top1": 0,
        "online_top3": 0,
        "online_top5": 0,
        "online_sec3": 0,
        "online_sec5": 0,
        "lead_sum": 0.0,
        "spins": 0,
    }

    for angle in angles:
        a_stats = {
            "spins": spins_per_angle,
            "online_locked": 0,
            "online_top1": 0,
            "online_top3": 0,
            "online_top5": 0,
            "online_sec3": 0,
            "online_sec5": 0,
            "fixed_locked": 0,
            "fixed_top5": 0,
            "leads_s": [],
        }
        for s_idx in range(spins_per_angle):
            seed = 1000 + len(per_angle) * 100 + s_idx
            decoded, truth = generate_synthetic_spin(
                angle_preset=angle,
                seed=seed,
                true_params=p_true,
                bounce_std_override=bounce_std,
            )
            # Fixed-parameter baseline (intentionally slightly off prior c0 to test assimilation gain)
            fixed_params = RouletteParams(
                c0=p_true.c0 * 1.18,
                c1=p_true.c1,
                omega_drop=p_true.omega_drop,
                drop_flight_s=p_true.drop_flight_s,
                bounce_std_pockets=bounce_std,
                lock_lead_s=4.0,
                mc_rollouts=400,
            )
            pipe_fixed = VideoPredictionPipeline(
                simulator=RouletteSimulator(fixed_params, allow_online_fitting=False),
            )
            rep_f, _ = pipe_fixed.run_decoded(
                decoded,
                actual_outcome_hint=str(truth.actual_pocket),
                actual_drop_t_hint=truth.true_drop_t,
            )
            if rep_f.locked_prediction is not None:
                a_stats["fixed_locked"] += 1
                totals["fixed_locked"] += 1
                if rep_f.hit_top3:
                    totals["fixed_top3"] += 1
                if rep_f.hit_top5:
                    a_stats["fixed_top5"] += 1
                    totals["fixed_top5"] += 1

            # Online-fitted world simulator (same slightly off starting prior, adapts causally online!)
            online_params = RouletteParams(
                c0=p_true.c0 * 1.18,
                c1=p_true.c1,
                omega_drop=p_true.omega_drop,
                drop_flight_s=p_true.drop_flight_s,
                bounce_std_pockets=bounce_std,
                lock_lead_s=4.0,
                mc_rollouts=500,
            )
            pipe_on = VideoPredictionPipeline(
                simulator=RouletteSimulator(online_params, allow_online_fitting=True),
            )
            rep_o, _ = pipe_on.run_decoded(
                decoded,
                actual_outcome_hint=str(truth.actual_pocket),
                actual_drop_t_hint=truth.true_drop_t,
            )
            totals["spins"] += 1
            if rep_o.locked_prediction is not None:
                a_stats["online_locked"] += 1
                totals["online_locked"] += 1
                if rep_o.hit_top1:
                    a_stats["online_top1"] += 1
                    totals["online_top1"] += 1
                if rep_o.hit_top3:
                    a_stats["online_top3"] += 1
                    totals["online_top3"] += 1
                if rep_o.hit_top5:
                    a_stats["online_top5"] += 1
                    totals["online_top5"] += 1
                if rep_o.hit_sector3:
                    a_stats["online_sec3"] += 1
                    totals["online_sec3"] += 1
                if rep_o.hit_sector5:
                    a_stats["online_sec5"] += 1
                    totals["online_sec5"] += 1
                if rep_o.actual_lead_s is not None:
                    a_stats["leads_s"].append(rep_o.actual_lead_s)
                    totals["lead_sum"] += rep_o.actual_lead_s

        n_l = max(1, a_stats["online_locked"])
        n_f = max(1, a_stats["fixed_locked"])
        per_angle[angle] = {
            "spins": spins_per_angle,
            "online_lock_rate": round(a_stats["online_locked"] / spins_per_angle, 3),
            "online_top1_acc": round(a_stats["online_top1"] / n_l, 3),
            "online_top3_acc": round(a_stats["online_top3"] / n_l, 3),
            "online_top5_acc": round(a_stats["online_top5"] / n_l, 3),
            "online_sector3_acc": round(a_stats["online_sec3"] / n_l, 3),
            "online_sector5_acc": round(a_stats["online_sec5"] / n_l, 3),
            "fixed_top5_acc": round(a_stats["fixed_top5"] / n_f, 3),
            "mean_lead_s": round(sum(a_stats["leads_s"]) / max(1, len(a_stats["leads_s"])), 2),
        }

    ol = max(1, totals["online_locked"])
    fl = max(1, totals["fixed_locked"])
    return {
        "random_baseline": {"top1": 0.027, "top3": 0.081, "top5": 0.135},
        "fixed_param_baseline": {
            "locked": totals["fixed_locked"],
            "top3_acc": round(totals["fixed_top3"] / fl, 3),
            "top5_acc": round(totals["fixed_top5"] / fl, 3),
        },
        "online_fitted_simulator": {
            "total_spins": totals["spins"],
            "locked": totals["online_locked"],
            "lock_rate": round(totals["online_locked"] / max(1, totals["spins"]), 3),
            "top1_acc": round(totals["online_top1"] / ol, 3),
            "top3_acc": round(totals["online_top3"] / ol, 3),
            "top5_acc": round(totals["online_top5"] / ol, 3),
            "sector3_acc": round(totals["online_sec3"] / ol, 3),
            "sector5_acc": round(totals["online_sec5"] / ol, 3),
            "mean_lead_s": round(totals["lead_sum"] / ol, 2),
        },
        "per_angle": per_angle,
    }
