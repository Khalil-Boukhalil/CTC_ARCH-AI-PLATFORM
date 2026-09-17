<script lang="ts">
	import { toast } from 'svelte-sonner';
	import { getFileContentById } from '$lib/apis/files';

	export let item: { id: string; name?: string; content_type?: string; meta?: Record<string, any> };
	let downloading = false;

	const download = async () => {
		if (!item?.id || downloading) return;
		downloading = true;
		try {
			// Native Open WebUI API: credentials stay in the authenticated browser
			// session and ownership/admin checks are enforced by the files router.
			const data = await getFileContentById(item.id);
			if (!data) throw new Error('Empty file response');
			const contentType = item.content_type ?? item.meta?.content_type ?? 'application/octet-stream';
			const objectUrl = URL.createObjectURL(new Blob([data], { type: contentType }));
			const link = document.createElement('a');
			link.href = objectUrl;
			link.download = item.name ?? 'artifact';
			link.style.display = 'none';
			document.body.appendChild(link);
			link.click();
			link.remove();
			// Let the browser consume the object URL before releasing it. Immediate
			// revocation can race the download in Safari and some Chromium builds.
			setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
		} catch (error) {
			console.error('Artifact download failed', error);
			toast.error('Could not download the file. Please try again.');
		} finally {
			downloading = false;
		}
	};
</script>

<button
	type="button"
	class="ctc-artifact-download"
	disabled={downloading}
	aria-label={`Download ${item?.name ?? 'artifact'}`}
	on:click|stopPropagation={download}
>
	{downloading ? 'Downloading…' : 'Download'}
</button>
