<script lang="ts">
	/**
	 * CTC ARCH Image studio.
	 *
	 * Image generation itself is unchanged: an explicit image request sent from
	 * the composer is detected by the AI Router's modality endpoint and handled
	 * by Open WebUI's native image pipeline (see ctc-image-generation.patch).
	 * This screen gives that capability a proper front door:
	 *
	 *   • a focused prompt that starts a new conversation with the request,
	 *     using the existing `/?q=` prefill behaviour of the chat route;
	 *   • a gallery of the employee's own image files from the existing
	 *     `GET /api/v1/files/` endpoint (generated images are stored there).
	 *
	 * Nothing here calls a new API or changes how images are produced.
	 */
	import { onMount, getContext } from 'svelte';
	import { goto } from '$app/navigation';
	import { toast } from 'svelte-sonner';

	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { config, user, WEBUI_NAME } from '$lib/stores';
	import { deleteFileById, getFiles } from '$lib/apis/files';
	import dayjs from '$lib/dayjs';

	import PageHeader from '$lib/ctc/PageHeader.svelte';
	import Icon from '$lib/ctc/Icon.svelte';

	const i18n = getContext('i18n');

	$: canGenerate =
		($config?.features?.enable_image_generation ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.image_generation ?? false));

	let prompt = '';
	let loading = true;
	let loadError = '';
	let images: any[] = [];
	let selected: any = null;
	let confirmDelete: any = null;
	let deleting = false;

	const isImage = (file: any) => {
		const type = file?.meta?.content_type ?? file?.content_type ?? '';
		const name = file?.meta?.name ?? file?.filename ?? '';
		return String(type).startsWith('image/') || /\.(png|jpe?g|webp|gif)$/i.test(String(name));
	};

	const fileUrl = (file: any) => `${WEBUI_API_BASE_URL}/files/${file.id}/content`;
	const fileName = (file: any) => file?.meta?.name ?? file?.filename ?? file?.id;
	const filePrompt = (file: any) => file?.meta?.data?.prompt ?? '';
	const fileModel = (file: any) => file?.meta?.data?.model ?? '';
	const fileChat = (file: any) => file?.meta?.data?.chat_id ?? '';
	const fileSize = (file: any) => {
		const bytes = file?.meta?.size;
		if (!Number.isFinite(bytes)) return '';
		if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
		return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
	};

	const load = async () => {
		loading = true;
		loadError = '';
		try {
			const response = (await getFiles(localStorage.token)) ?? [];
			// The files endpoint returns `{ items, total }`; older builds returned a list.
			const files: any[] = Array.isArray(response) ? response : (response?.items ?? []);
			images = files
				.filter(isImage)
				.sort((a: any, b: any) => (b.updated_at ?? b.created_at ?? 0) - (a.updated_at ?? a.created_at ?? 0));
		} catch (error) {
			loadError = `${error}`;
		} finally {
			loading = false;
		}
	};

	const generate = async () => {
		const text = prompt.trim();
		if (!text) return;
		const request = /^(generate|create|draw|make|render|design)\b/i.test(text)
			? text
			: `Generate an image of ${text}`;
		await goto(`/?q=${encodeURIComponent(request)}`);
	};

	const remove = async () => {
		if (!confirmDelete || deleting) return;
		deleting = true;
		try {
			await deleteFileById(localStorage.token, confirmDelete.id);
			images = images.filter((item) => item.id !== confirmDelete.id);
			if (selected?.id === confirmDelete.id) selected = null;
			confirmDelete = null;
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			deleting = false;
		}
	};

	const onKey = (event: KeyboardEvent) => {
		if (event.key === 'Escape') {
			selected = null;
			confirmDelete = null;
		}
	};

	onMount(load);
</script>

<svelte:head>
	<title>Images · {$WEBUI_NAME}</title>
</svelte:head>

<svelte:window on:keydown={onKey} />

<div class="ctc-page">
	<PageHeader eyebrow="Workspace" title="Image studio">
		<svelte:fragment slot="actions">
			<button class="ctc-btn ctc-btn-ghost" on:click={load} disabled={loading} aria-label="Refresh">
				<Icon name="refresh" size={14} />
				Refresh
			</button>
		</svelte:fragment>
	</PageHeader>

	<div class="ctc-page-scroll">
		<div class="ctc-page-inner">
			{#if canGenerate}
				<div class="ctc-images-intro">
					<form class="ctc-panel ctc-images-prompt" on:submit|preventDefault={generate}>
						<label class="ctc-label" for="ctc-image-prompt">Describe the image</label>
						<textarea
							id="ctc-image-prompt"
							class="ctc-field"
							bind:value={prompt}
							placeholder="e.g. Street-level view of a six-storey residential block with a brick and timber façade, late afternoon light"
							on:keydown={(e) => {
								if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
									e.preventDefault();
									generate();
								}
							}}
						></textarea>
						<div class="ctc-images-prompt-actions">
							<span class="ctc-help" style="margin: 0">
								Opens a new conversation with your request. The result appears in the chat and here.
							</span>
							<button class="ctc-btn ctc-btn-primary" type="submit" disabled={!prompt.trim()}>
								<Icon name="sparkle" size={14} />
								Generate
							</button>
						</div>
					</form>

					<aside class="ctc-panel ctc-images-tips">
						<div class="ctc-panel-title">Writing a good brief</div>
						<ul>
							<li>Name the subject first: a building, a material, a space, a detail.</li>
							<li>Add viewpoint and scale — street level, aerial, section, close-up.</li>
							<li>State materials, light and mood; avoid long lists of adjectives.</li>
							<li>Generated images are concepts, not construction information.</li>
						</ul>
					</aside>
				</div>
			{:else}
				<div class="ctc-alert ctc-alert-info" style="margin-bottom: 20px">
					<span>
						Image generation is not enabled for your account. Your existing image files are listed below.
					</span>
				</div>
			{/if}

			<div class="ctc-section-head">
				<h2 class="ctc-section-title">Your images</h2>
				{#if !loading && !loadError}
					<span class="ctc-muted" style="font-size: var(--ctc-fs-sm)">{images.length} {images.length === 1 ? 'file' : 'files'}</span>
				{/if}
			</div>

			{#if loading}
				<div class="ctc-images-grid" aria-busy="true">
					{#each Array(8) as _}
						<div class="ctc-skeleton" style="aspect-ratio: 1 / 1; border-radius: var(--ctc-r-lg)"></div>
					{/each}
				</div>
			{:else if loadError}
				<div class="ctc-panel">
					<div class="ctc-empty">
						<div class="ctc-empty-icon"><Icon name="warning" size={18} /></div>
						<div class="ctc-empty-title">Images could not be loaded</div>
						<p class="ctc-empty-text">{loadError}</p>
						<div class="ctc-empty-actions">
							<button class="ctc-btn ctc-btn-secondary" on:click={load}>Try again</button>
						</div>
					</div>
				</div>
			{:else if images.length === 0}
				<div class="ctc-panel">
					<div class="ctc-empty">
						<div class="ctc-empty-icon"><Icon name="images" size={18} /></div>
						<div class="ctc-empty-title">No images yet</div>
						<p class="ctc-empty-text">
							Images you generate or upload in conversations will appear here.
						</p>
					</div>
				</div>
			{:else}
				<div class="ctc-images-grid">
					{#each images as file (file.id)}
						<div class="ctc-card ctc-card-hover ctc-image-card">
							<button
								type="button"
								style="display: block; width: 100%; height: 100%; padding: 0; border: 0; background: none; cursor: zoom-in;"
								on:click={() => (selected = file)}
								aria-label={`Open ${fileName(file)}`}
							>
								<img src={fileUrl(file)} alt={fileName(file)} loading="lazy" />
							</button>
							<div class="ctc-image-card-meta">
								<span class="ctc-truncate" title={filePrompt(file) || fileName(file)}>
									{filePrompt(file) || fileName(file)}
								</span>
								<span class="ctc-image-card-actions">
									<a href={fileUrl(file)} download={fileName(file)} aria-label="Download" title="Download">
										<Icon name="download" size={13} />
									</a>
									<button type="button" aria-label="Delete" title="Delete" on:click={() => (confirmDelete = file)}>
										<Icon name="trash" size={13} />
									</button>
								</span>
							</div>
						</div>
					{/each}
				</div>
			{/if}
		</div>
	</div>
</div>

{#if selected}
	<div class="ctc-lightbox" role="dialog" aria-modal="true" aria-label={fileName(selected)}>
		<div class="ctc-lightbox-bar">
			<div class="min-w-0">
				<div class="ctc-truncate" style="font-weight: 600" title={filePrompt(selected) || fileName(selected)}>
					{filePrompt(selected) || fileName(selected)}
				</div>
				<div style="opacity: 0.7" class="ctc-truncate">
					{dayjs((selected.updated_at ?? selected.created_at ?? 0) * 1000).format('LLL')}
					{#if fileSize(selected)} · {fileSize(selected)}{/if}
					{#if fileModel(selected)} · Model used: {fileModel(selected)}{/if}
				</div>
			</div>
			<div class="flex items-center gap-1">
				{#if fileChat(selected)}
					<a class="ctc-btn ctc-btn-sm" style="color: rgba(255,255,255,0.85)" href="/c/{fileChat(selected)}" on:click={() => (selected = null)}>
						<Icon name="chats" size={14} />
						Open conversation
					</a>
				{/if}
				<a class="ctc-icon-btn" href={fileUrl(selected)} download={fileName(selected)} aria-label="Download">
					<Icon name="download" size={16} />
				</a>
				<button class="ctc-icon-btn" on:click={() => (confirmDelete = selected)} aria-label="Delete">
					<Icon name="trash" size={16} />
				</button>
				<button class="ctc-icon-btn" on:click={() => (selected = null)} aria-label={$i18n.t('Close')}>
					<Icon name="close" size={16} />
				</button>
			</div>
		</div>
		<div class="ctc-lightbox-stage" role="presentation" on:click|self={() => (selected = null)}>
			<img src={fileUrl(selected)} alt={fileName(selected)} />
		</div>
	</div>
{/if}

{#if confirmDelete}
	<div class="ctc-scrim" role="presentation" on:click|self={() => (confirmDelete = null)}>
		<div class="ctc-dialog ctc-dialog-danger" role="dialog" aria-modal="true" aria-labelledby="ctc-delete-image-title">
			<div class="ctc-dialog-head">
				<h2 class="ctc-dialog-title" id="ctc-delete-image-title">Delete image</h2>
				<p class="ctc-dialog-text">
					<strong>{fileName(confirmDelete)}</strong> will be removed from your files. Conversations
					that reference it will no longer be able to display it.
				</p>
			</div>
			<div class="ctc-dialog-foot">
				<button class="ctc-btn ctc-btn-secondary" on:click={() => (confirmDelete = null)}>
					{$i18n.t('Cancel')}
				</button>
				<button class="ctc-btn ctc-btn-danger-solid" on:click={remove} disabled={deleting}>
					{deleting ? 'Deleting…' : 'Delete'}
				</button>
			</div>
		</div>
	</div>
{/if}
