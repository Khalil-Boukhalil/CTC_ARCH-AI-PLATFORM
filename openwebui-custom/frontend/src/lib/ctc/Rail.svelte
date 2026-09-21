<script lang="ts">
	/**
	 * CTC ARCH primary navigation rail.
	 *
	 * The persistent, always-dark left rail is the spine of the application
	 * shell. It carries the workspace identity and the product's primary
	 * destinations; the upstream sidebar becomes a contextual "Conversations"
	 * panel beside it.
	 *
	 * `variant="list"` renders the same destinations as a stacked list for the
	 * mobile sidebar, where the rail is not shown.
	 *
	 * Every destination here already exists in the product. Nothing new is
	 * fabricated: Home is the new-chat route, Projects are Open WebUI folders,
	 * Shared Projects is the collaboration workspace, Images lists the user's
	 * generated image files, and the admin entries point at the existing admin
	 * panel and dashboard.
	 */
	import { getContext } from 'svelte';
	import { page } from '$app/stores';
	import { goto } from '$app/navigation';

	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { config, mobile, showSettings, showSidebar, user, WEBUI_NAME } from '$lib/stores';

	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import UserMenu from '$lib/components/layout/Sidebar/UserMenu.svelte';
	import Icon from './Icon.svelte';

	const i18n = getContext('i18n');

	export let variant: 'rail' | 'list' = 'rail';

	$: path = $page.url.pathname;

	$: canUseFolders =
		($config?.features?.enable_folders ?? true) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.folders ?? true));

	$: canUseImages =
		($config?.features?.enable_image_generation ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.image_generation ?? false));

	$: isAdmin = $user?.role === 'admin';

	$: homeActive = path === '/' || path.startsWith('/c/');
	$: projectsActive = path.startsWith('/projects') || path.startsWith('/folders');
	$: sharedActive = path.startsWith('/collaboration');
	$: imagesActive = path.startsWith('/images');
	$: videosActive = path.startsWith('/videos');
	$: adminActive = path.startsWith('/admin');

	const startNewChat = async () => {
		if ($mobile) showSidebar.set(false);
		if (path !== '/') {
			await goto('/');
		}
		// Upstream keeps a hidden new-chat trigger in the chat navbar; using it
		// resets the composer exactly like the sidebar's own button.
		document.getElementById('new-chat-button')?.click();
	};

	const openConversations = () => {
		showSidebar.set(!$showSidebar);
	};

	const closeOnMobile = () => {
		if ($mobile) showSidebar.set(false);
	};
</script>

{#if variant === 'rail'}
	<nav class="ctc-rail" aria-label="Primary">
		<a class="ctc-rail-brand" href="/" on:click|preventDefault={startNewChat} aria-label={$WEBUI_NAME}>
			<span class="ctc-rail-logo">
				<img
					crossorigin="anonymous"
					src="{WEBUI_BASE_URL}/static/ctc-arch-logo.jpg"
					alt=""
					draggable="false"
				/>
			</span>
		</a>

		<div class="ctc-rail-group">
			<Tooltip content="Home · new conversation" placement="right">
				<a
					class="ctc-rail-item"
					href="/"
					data-active={homeActive}
					aria-current={homeActive ? 'page' : undefined}
					on:click|preventDefault={startNewChat}
				>
					<Icon name="home" size={20} />
					<span>Home</span>
				</a>
			</Tooltip>

			<Tooltip content={$showSidebar ? 'Hide conversations' : 'Show conversations'} placement="right">
				<button
					type="button"
					class="ctc-rail-item"
					aria-pressed={$showSidebar}
					data-active={$showSidebar}
					on:click={openConversations}
				>
					<Icon name="chats" size={20} />
					<span>Chats</span>
				</button>
			</Tooltip>

			{#if canUseFolders}
				<Tooltip content="Projects" placement="right">
					<a
						class="ctc-rail-item"
						href="/projects"
						data-active={projectsActive}
						aria-current={projectsActive ? 'page' : undefined}
						on:click={closeOnMobile}
					>
						<Icon name="projects" size={20} />
						<span>Projects</span>
					</a>
				</Tooltip>
			{/if}

			<Tooltip content="Shared Projects" placement="right">
				<a
					class="ctc-rail-item"
					href="/collaboration"
					data-active={sharedActive}
					aria-current={sharedActive ? 'page' : undefined}
					on:click={closeOnMobile}
				>
					<Icon name="shared" size={20} />
					<span>Shared</span>
				</a>
			</Tooltip>

			{#if canUseImages}
				<Tooltip content="Image studio" placement="right">
					<a
						class="ctc-rail-item"
						href="/images"
						data-active={imagesActive}
						aria-current={imagesActive ? 'page' : undefined}
						on:click={closeOnMobile}
					>
						<Icon name="images" size={20} />
						<span>Images</span>
					</a>
				</Tooltip>
			{/if}

			<Tooltip content="Video Generation" placement="right">
				<a class="ctc-rail-item" href="/videos" data-active={videosActive} aria-current={videosActive ? 'page' : undefined} on:click={closeOnMobile}>
					<Icon name="video" size={20} /><span>Video</span>
				</a>
			</Tooltip>
		</div>

		{#if isAdmin}
			<div class="ctc-rail-group ctc-rail-group-admin" aria-label="Administration">
				<div class="ctc-rail-rule"></div>
				<Tooltip content="Insights dashboard" placement="right">
					<a class="ctc-rail-item" href="/admin/" data-active={false}>
						<Icon name="dashboard" size={20} />
						<span>Insights</span>
					</a>
				</Tooltip>
				<Tooltip content="Administration" placement="right">
					<a
						class="ctc-rail-item"
						href="/admin"
						data-active={adminActive}
						aria-current={adminActive ? 'page' : undefined}
					>
						<Icon name="admin" size={20} />
						<span>Admin</span>
					</a>
				</Tooltip>
			</div>
		{/if}

		<div class="ctc-rail-foot">
			<Tooltip content={$i18n.t('Settings')} placement="right">
				<button
					type="button"
					class="ctc-rail-item"
					on:click={() => showSettings.set(true)}
					aria-label={$i18n.t('Settings')}
				>
					<Icon name="settings" size={20} />
					<span>Settings</span>
				</button>
			</Tooltip>

			{#if $user}
				<UserMenu
					role={$user?.role}
					profile={$config?.features?.enable_user_status ?? true}
					className="w-[248px]"
					align="start"
				>
					<button
						type="button"
						class="ctc-rail-user"
						aria-label={$i18n.t('User menu')}
						title={$user?.name}
					>
						<img
							src={`${WEBUI_API_BASE_URL}/users/${$user?.id}/profile/image`}
							alt=""
							draggable="false"
						/>
						{#if $config?.features?.enable_user_status}
							<span class="ctc-rail-user-dot" aria-hidden="true"></span>
						{/if}
					</button>
				</UserMenu>
			{/if}
		</div>
	</nav>
{:else}
	<nav class="ctc-mobile-nav" aria-label="Primary">
		<a class="ctc-mobile-nav-item" href="/" data-active={homeActive} on:click|preventDefault={startNewChat}>
			<Icon name="home" size={18} />
			<span>Home</span>
		</a>
		{#if canUseFolders}
			<a class="ctc-mobile-nav-item" href="/projects" data-active={projectsActive} on:click={closeOnMobile}>
				<Icon name="projects" size={18} />
				<span>Projects</span>
			</a>
		{/if}
		<a class="ctc-mobile-nav-item" href="/collaboration" data-active={sharedActive} on:click={closeOnMobile}>
			<Icon name="shared" size={18} />
			<span>Shared Projects</span>
		</a>
		{#if canUseImages}
			<a class="ctc-mobile-nav-item" href="/images" data-active={imagesActive} on:click={closeOnMobile}>
				<Icon name="images" size={18} />
				<span>Images</span>
			</a>
		{/if}
		<a class="ctc-mobile-nav-item" href="/videos" data-active={videosActive} on:click={closeOnMobile}>
			<Icon name="video" size={18} /><span>Video Generation</span>
		</a>
		{#if isAdmin}
			<a class="ctc-mobile-nav-item" href="/admin/" data-active={false}>
				<Icon name="dashboard" size={18} />
				<span>Insights</span>
			</a>
			<a class="ctc-mobile-nav-item" href="/admin" data-active={adminActive} on:click={closeOnMobile}>
				<Icon name="admin" size={18} />
				<span>Administration</span>
			</a>
		{/if}
	</nav>
{/if}
