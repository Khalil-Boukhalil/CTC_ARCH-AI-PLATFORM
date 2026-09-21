<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { WEBUI_NAME } from '$lib/stores';
	import PageHeader from '$lib/ctc/PageHeader.svelte';
	import Icon from '$lib/ctc/Icon.svelte';
	import {
		fetchVideoContent,
		getVideoConfig,
		listVideoJobs,
		pollVideoJob,
		submitVideoJob
	} from '$lib/apis/videos';

	let config: any = null;
	let jobs: any[] = [];
	let loading = true;
	let submitting = false;
	let error = '';
	let prompt = '';
	let tier = 'FAST';
	let aspectRatio = '';
	let duration = 0;
	let resolution = '';
	let timer: ReturnType<typeof setInterval> | null = null;
	let videoUrls: Record<string, string> = {};
	let loadingVideo: Record<string, boolean> = {};

	$: selectedTier = config?.tiers?.find((item: any) => item.tier === tier);
	$: estimatedCost = selectedTier?.estimated_cost_usd?.[resolution]?.[String(duration)] ?? null;
	$: activeJobs = jobs.filter((item) => item.status === 'pending' || item.status === 'in_progress' || item.status === 'submitting');

	const token = () => localStorage.token;
	const setTierDefaults = (nextTier: string) => {
		tier = nextTier;
		const selected = config?.tiers?.find((item: any) => item.tier === nextTier);
		if (!selected) return;
		aspectRatio = selected.supported_aspect_ratios.includes(aspectRatio) ? aspectRatio : selected.supported_aspect_ratios[0];
		duration = selected.supported_durations.includes(duration) ? duration : selected.supported_durations[0];
		resolution = selected.supported_resolutions.includes(resolution) ? resolution : selected.supported_resolutions[0];
	};

	const loadVideo = async (job: any, automatic = false) => {
		if (videoUrls[job.id] || loadingVideo[job.id]) return;
		loadingVideo = { ...loadingVideo, [job.id]: true };
		try {
			const blob = await fetchVideoContent(token(), job.id);
			videoUrls = { ...videoUrls, [job.id]: URL.createObjectURL(blob) };
		} catch (loadError) {
			if (!automatic) toast.error(`${loadError}`);
		} finally {
			loadingVideo = { ...loadingVideo, [job.id]: false };
		}
	};

	const refreshActive = async () => {
		if (!activeJobs.length) return;
		for (const current of activeJobs) {
			try {
				const updated = await pollVideoJob(token(), current.id);
				jobs = jobs.map((item) => (item.id === updated.id ? updated : item));
				if (updated.status === 'completed') await loadVideo(updated, true);
			} catch (pollError) {
				console.warn('Video job polling failed', pollError);
			}
		}
	};

	const load = async () => {
		loading = true;
		error = '';
		try {
			[config, jobs] = await Promise.all([getVideoConfig(token()), listVideoJobs(token())]);
			setTierDefaults(config.tiers.some((item: any) => item.tier === 'FAST') ? 'FAST' : config.tiers[0].tier);
		} catch (loadError) {
			error = `${loadError}`;
		} finally {
			loading = false;
		}
	};

	const generate = async () => {
		if (submitting || !prompt.trim() || !selectedTier) return;
		submitting = true;
		try {
			const created = await submitVideoJob(token(), {
				prompt: prompt.trim(), tier, aspect_ratio: aspectRatio, duration, resolution
			});
			jobs = [created, ...jobs.filter((item) => item.id !== created.id)];
			prompt = '';
			toast.success('Video generation queued');
		} catch (submitError) {
			toast.error(`${submitError}`);
		} finally {
			submitting = false;
		}
	};

	const download = async (job: any) => {
		try {
			const blob = await fetchVideoContent(token(), job.id, true);
			const url = URL.createObjectURL(blob);
			const link = document.createElement('a');
			link.href = url;
			link.download = `ctc-video-${job.id}.mp4`;
			link.click();
			URL.revokeObjectURL(url);
		} catch (downloadError) {
			toast.error(`${downloadError}`);
		}
	};

	const statusLabel = (status: string) => ({
		submitting: 'Queued', pending: 'Queued', in_progress: 'Generating', completed: 'Completed',
		failed: 'Failed', cancelled: 'Cancelled', expired: 'Expired'
	}[status] ?? status);

	onMount(() => {
		load();
		timer = setInterval(refreshActive, 30000);
	});

	onDestroy(() => {
		if (timer) clearInterval(timer);
		Object.values(videoUrls).forEach((url) => URL.revokeObjectURL(url));
	});
</script>

<svelte:head><title>Video Generation · {$WEBUI_NAME}</title></svelte:head>

<div class="ctc-page">
	<PageHeader eyebrow="Workspace" title="Video Generation">
		<svelte:fragment slot="actions">
			<button class="ctc-btn ctc-btn-ghost" on:click={load} disabled={loading}><Icon name="refresh" size={14} /> Refresh</button>
		</svelte:fragment>
	</PageHeader>

	<div class="ctc-page-scroll">
		<div class="ctc-page-inner ctc-video-page">
			{#if loading}
				<div class="ctc-panel"><div class="ctc-empty"><div class="ctc-empty-title">Loading video capabilities…</div></div></div>
			{:else if error}
				<div class="ctc-panel"><div class="ctc-empty"><div class="ctc-empty-icon"><Icon name="warning" size={18} /></div><div class="ctc-empty-title">Video generation is unavailable</div><p class="ctc-empty-text">{error}</p><button class="ctc-btn ctc-btn-secondary" on:click={load}>Try again</button></div></div>
			{:else}
				<form class="ctc-panel ctc-video-form" on:submit|preventDefault={generate}>
					<label class="ctc-label" for="ctc-video-prompt">Prompt</label>
					<textarea id="ctc-video-prompt" class="ctc-field" bind:value={prompt} maxlength="2000" placeholder="Describe the scene, motion, camera, lighting and sound…"></textarea>

					<fieldset class="ctc-video-fieldset"><legend class="ctc-label">Quality</legend>
						<div class="ctc-video-tiers">
							{#each config.tiers as item}
								<button type="button" class:active={tier === item.tier} on:click={() => setTierDefaults(item.tier)}>
									<strong>{item.tier}</strong><span>{item.summary}</span><small>{item.model_name}</small>
								</button>
							{/each}
						</div>
					</fieldset>

					<div class="ctc-video-options">
						<label><span class="ctc-label">Aspect ratio</span><select class="ctc-field" bind:value={aspectRatio}>{#each selectedTier.supported_aspect_ratios as value}<option>{value}</option>{/each}</select></label>
						<label><span class="ctc-label">Duration</span><select class="ctc-field" bind:value={duration}>{#each selectedTier.supported_durations as value}<option value={value}>{value} seconds</option>{/each}</select></label>
						<label><span class="ctc-label">Resolution</span><select class="ctc-field" bind:value={resolution}>{#each selectedTier.supported_resolutions as value}<option>{value}</option>{/each}</select></label>
					</div>

					<div class="ctc-video-submit">
						<div><strong>{estimatedCost !== null ? `Estimated cost: $${Number(estimatedCost).toFixed(2)}` : 'Cost depends on current provider pricing.'}</strong><span>Final provider cost is recorded after completion. Generation may take several minutes.</span></div>
						<button class="ctc-btn ctc-btn-primary" type="submit" disabled={submitting || !prompt.trim()}><Icon name="video" size={14} />{submitting ? 'Submitting…' : 'Generate Video'}</button>
					</div>
				</form>

				<div class="ctc-section-head"><h2 class="ctc-section-title">Your recent video jobs</h2><span class="ctc-muted">{jobs.length} jobs</span></div>
				{#if jobs.length === 0}
					<div class="ctc-panel"><div class="ctc-empty"><div class="ctc-empty-icon"><Icon name="video" size={18} /></div><div class="ctc-empty-title">No videos yet</div><p class="ctc-empty-text">Submit a prompt above. You can leave this page and return while it generates.</p></div></div>
				{:else}
					<div class="ctc-video-jobs">
						{#each jobs as job (job.id)}
							<article class="ctc-panel ctc-video-job">
								<div class="ctc-video-job-head"><div><strong>{job.tier} · {job.resolution} · {job.duration_seconds}s · {job.aspect_ratio}</strong><span>{job.model_id}</span></div><span class="ctc-video-status" data-status={job.status}>{statusLabel(job.status)}</span></div>
								{#if job.status === 'completed'}
									{#if videoUrls[job.id]}
										<!-- svelte-ignore a11y_media_has_caption (generated media has no separate caption track) -->
										<video controls playsinline src={videoUrls[job.id]}></video>
									{:else}<button class="ctc-btn ctc-btn-secondary" on:click={() => loadVideo(job)} disabled={loadingVideo[job.id]}>{loadingVideo[job.id] ? 'Loading…' : 'Load video'}</button>{/if}
									<div class="ctc-video-job-actions"><span>{job.provider_cost_usd !== null ? `Provider cost: $${Number(job.provider_cost_usd).toFixed(4)}` : 'Provider cost unavailable'}</span><button class="ctc-btn ctc-btn-ghost" on:click={() => download(job)}><Icon name="download" size={14} /> Download</button></div>
								{:else if job.status === 'failed' || job.status === 'cancelled' || job.status === 'expired'}
									<div class="ctc-alert ctc-alert-info">{job.error_message || `This job ${job.status}.`}</div>
								{:else}
									<div class="ctc-video-progress"><span></span><p>{job.status === 'pending' ? 'Waiting for provider capacity…' : 'The provider is generating your video…'}</p></div>
								{/if}
							</article>
						{/each}
					</div>
				{/if}
				<div class="ctc-alert ctc-alert-info">Generated video outputs are retained temporarily by OpenRouter for asynchronous retrieval. Download important results promptly; CTC ARCH does not permanently store the video file.</div>
			{/if}
		</div>
	</div>
</div>
