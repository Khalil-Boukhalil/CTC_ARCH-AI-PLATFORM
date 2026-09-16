<script lang="ts">
	import { icons } from './icons';

	/** Name from the CTC ARCH icon set (see icons.ts). */
	export let name: string;
	/** Rendered size in px. */
	export let size: number | string = 16;
	export let strokeWidth: number | string = 1.5;
	export let className = '';
</script>

<svg
	viewBox="0 0 24 24"
	fill="none"
	stroke="currentColor"
	stroke-width={strokeWidth}
	stroke-linecap="round"
	stroke-linejoin="round"
	width={size}
	height={size}
	class={className}
	aria-hidden="true"
	focusable="false"
>
	<path d={icons[name] ?? icons.info} />
</svg>
