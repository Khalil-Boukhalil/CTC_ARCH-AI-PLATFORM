<script lang="ts">
	/**
	 * CTC-ARCH Shared Projects.
	 *
	 * Premium UI v2 over the existing collaboration V1/V2/V3 backend. Every request,
	 * WebSocket message type, reconnect timing, optimistic-concurrency `version`
	 * and RBAC check below is unchanged from the previous implementation — only
	 * the information architecture and presentation are new.
	 */
	import { onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { user } from '$lib/stores';
	import Markdown from '$lib/components/chat/Messages/Markdown.svelte';
	import PageHeader from '$lib/ctc/PageHeader.svelte';
	import Icon from '$lib/ctc/Icon.svelte';
	import {
		addMember, addReaction, archiveProject, cancelAiJob, collaborationSocket, createChat, createProject,
		deleteProjectFile, downloadProjectFile, getActivity, getCollaborationAnalytics, getProject,
		getReactions, getUnread, listFiles, listNotifications, listProjects, markChatRead, projectSocket,
		readNotification, removeMember, removeReaction, renameProject, retryAiJob, sendMessage, syncChat, transferOwnership,
		updateMember, uploadProjectFile
	} from '$lib/apis/collaboration';

	let projects: any[] = [];
	let project: any = null;
	let selectedChat: any = null;
	let messages: any[] = [];
	let presence: any[] = [];
	let projectPresence: any[] = [];
	let typing: any[] = [];
	let activity: any[] = [];
	let notifications: any[] = [];
	let unread: any = { chats: {}, projects: {}, notifications: 0 };
	let files: any[] = [];
	let reactions: Record<string, any[]> = {};
	let analytics: any = null;
	let loading = true;
	let sending = false;
	let projectName = '';
	let chatTitle = '';
	let memberEmail = '';
	let memberRole = 'editor';
	let prompt = '';
	let socket: WebSocket | null = null;
	let projectUpdates: WebSocket | null = null;
	let heartbeat: ReturnType<typeof setInterval> | null = null;
	let reconnect: ReturnType<typeof setTimeout> | null = null;
	let projectHeartbeat: ReturnType<typeof setInterval> | null = null;
	let projectReconnect: ReturnType<typeof setTimeout> | null = null;
	let messageList: HTMLDivElement;
	let lastSequence = 0;
	let lastSyncAt: string | undefined;
	let typingSentAt = 0;
	let typingStop: ReturnType<typeof setTimeout> | null = null;
	let selfId = '';

	/* ---- presentation-only state ---- */
	let tab: 'overview' | 'chats' | 'files' | 'members' | 'activity' | 'insights' = 'overview';
	let projectQuery = '';
	let chatConnection: 'online' | 'reconnecting' = 'online';
	let showNotifications = false;
	let showProjectMenu = false;
	let showNewProject = false;
	let showNewChat = false;
	let showAddMember = false;
	let railOpen = false;
	let dialog: any = null;
	let fileDragOver = false;

	const REACTIONS = ['❤️', '✅', '👍', '👀'];

	const token = () => localStorage.token ?? '';
	const canWrite = () => ['owner', 'editor'].includes(project?.current_user_role);
	const isOwner = () => project?.current_user_role === 'owner';
	$: isAdmin = $user?.role === 'admin';
	$: archived = Boolean(project?.archived_at);
	$: chats = project?.chats ?? [];
	$: members = project?.members ?? [];

	/* ------------------------------------------------------------------ *
	 * Formatting helpers (display only)
	 * ------------------------------------------------------------------ */

	function initials(name: string) {
		const parts = `${name ?? ''}`.trim().split(/\s+/).filter(Boolean);
		if (!parts.length) return '?';
		return (parts[0][0] + (parts[1]?.[0] ?? '')).toUpperCase();
	}

	function relativeTime(value: string) {
		if (!value) return '';
		const then = new Date(value).getTime();
		if (Number.isNaN(then)) return '';
		const seconds = Math.round((Date.now() - then) / 1000);
		if (seconds < 60) return 'just now';
		const minutes = Math.round(seconds / 60);
		if (minutes < 60) return `${minutes}m ago`;
		const hours = Math.round(minutes / 60);
		if (hours < 24) return `${hours}h ago`;
		const days = Math.round(hours / 24);
		if (days < 7) return `${days}d ago`;
		return new Date(value).toLocaleDateString();
	}

	function exactTime(value: string) {
		return value ? new Date(value).toLocaleString() : '';
	}

	function fileSize(bytes: number) {
		if (!Number.isFinite(bytes)) return '';
		if (bytes < 1024) return `${bytes} B`;
		if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
		return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
	}

	/** Turn backend audit actions into employee-facing sentences. */
	function activitySentence(event: any) {
		const name = event.details?.name;
		const title = event.details?.title;
		switch (event.action) {
			case 'project.created':
				return `created the project${name ? ` ${name}` : ''}`;
			case 'project.renamed':
				return `renamed the project${name ? ` to ${name}` : ''}`;
			case 'project.archived':
				return 'archived the project';
			case 'project.restored':
				return 'restored the project';
			case 'project.ownership_transferred':
				return 'transferred ownership of the project';
			case 'chat.created':
				return `started the shared chat${title ? ` ${title}` : ''}`;
			case 'message.sent':
				return 'sent a message';
			case 'ai.requested':
				return 'asked CTC-ARCH AI for a response';
			case 'ai.retried':
				return 'retried an AI response';
			case 'ai.cancel_requested':
				return 'cancelled an AI response';
			case 'member.added':
				return `added ${event.details?.email ?? 'a member'}${event.details?.role ? ` as ${event.details.role}` : ''}`;
			case 'member.removed':
				return `removed ${event.details?.email ?? 'a member'}`;
			case 'member.role_changed':
				return `changed ${event.details?.email ?? 'a member'}'s access${event.details?.role ? ` to ${event.details.role}` : ''}`;
			case 'file.added':
				return `uploaded ${name ?? 'a file'}`;
			case 'file.removed':
				return `removed ${name ?? 'a file'}`;
			default:
				return event.action.replaceAll('.', ' ');
		}
	}

	function activityTone(action: string) {
		if (action.startsWith('ai.')) return 'accent';
		if (action.startsWith('project.') || action.startsWith('member.')) return 'gold';
		return 'default';
	}

	function notificationSentence(item: any) {
		return item.title;
	}

	/* ------------------------------------------------------------------ *
	 * Data + realtime (unchanged behaviour)
	 * ------------------------------------------------------------------ */

	function upsertMessage(message: any) {
		const index = messages.findIndex((item) => item.id === message.id);
		messages = index < 0 ? [...messages, message] : messages.map((item, i) => i === index ? { ...item, ...message } : item);
		messages = [...messages].sort((a, b) => a.sequence - b.sequence);
		lastSequence = Math.max(lastSequence, Number(message.sequence) || 0);
		tick().then(() => { if (messageList) messageList.scrollTop = messageList.scrollHeight; });
	}

	async function loadProjects() {
		projects = await listProjects(token());
		[notifications, unread] = await Promise.all([listNotifications(token()).catch(() => []), getUnread(token()).catch(() => unread)]);
		if (!project && projects.length) await selectProject(projects[0]);
	}

	async function selectProject(item: any) {
		closeSocket(); closeProjectSocket(); selectedChat = null; messages = []; presence = []; projectPresence = []; activity = [];
		railOpen = false;
		tab = 'overview';
		project = await getProject(token(), item.id);
		activity = await getActivity(token(), item.id).catch(() => []);
		files = await listFiles(token(), item.id).catch(() => []);
		connectProjectSocket(item.id);
	}

	function connectProjectSocket(projectId: string) {
		projectUpdates = projectSocket(projectId);
		projectUpdates.onopen = () => projectUpdates?.send(JSON.stringify({ type: 'authenticate', token: token() }));
		projectUpdates.onmessage = async ({ data }) => {
			const event = JSON.parse(data);
			if (event.type === 'project.presence') projectPresence = event.users;
			if (event.type === 'file.added') files = [event.file, ...files.filter((item) => item.id !== event.file.id)];
			if (event.type === 'file.removed') files = files.filter((item) => item.id !== event.file_id);
			if (['chat.created', 'project.members_changed'].includes(event.type) && project?.id === projectId) {
				project = await getProject(token(), projectId).catch(() => project);
				projects = await listProjects(token()).catch(() => projects);
			}
			if (event.type === 'project.updated' && project?.id === projectId) {
				project = await getProject(token(), projectId).catch(() => project);
				projects = await listProjects(token()).catch(() => projects);
			}
			if (['project.members_changed', 'project.updated'].includes(event.type)) {
				[notifications, unread] = await Promise.all([listNotifications(token()).catch(() => notifications), getUnread(token()).catch(() => unread)]);
			}
			if (event.type !== 'heartbeat_ack' && project?.id === projectId) activity = await getActivity(token(), projectId).catch(() => activity);
		};
		projectUpdates.onclose = () => {
			if (projectHeartbeat) clearInterval(projectHeartbeat); projectHeartbeat = null;
			if (project?.id === projectId) projectReconnect = setTimeout(() => connectProjectSocket(projectId), 1500);
		};
		projectHeartbeat = setInterval(() => {
			if (projectUpdates?.readyState === WebSocket.OPEN) projectUpdates.send(JSON.stringify({ type: 'heartbeat' }));
		}, 20000);
	}

	async function selectChat(chat: any) {
		closeSocket(); selectedChat = chat; presence = []; typing = []; messages = []; lastSequence = 0; lastSyncAt = undefined;
		tab = 'chats';
		await recoverChat(chat.id);
		connectSocket(chat.id);
		await tick(); if (messageList) messageList.scrollTop = messageList.scrollHeight;
	}

	async function recoverChat(chatId: string) {
		const result = await syncChat(token(), chatId, lastSequence, lastSyncAt);
		for (const message of result.messages) upsertMessage(message);
		await Promise.all(result.messages.map(async (message: any) => reactions[message.id] = await getReactions(token(), message.id).catch(() => reactions[message.id] ?? [])));
		reactions = { ...reactions };
		lastSequence = Math.max(lastSequence, Number(result.cursor.max_sequence) || 0);
		lastSyncAt = result.cursor.server_time;
		await markChatRead(token(), chatId).catch(() => undefined);
		unread = await getUnread(token()).catch(() => unread);
	}

	function connectSocket(chatId: string) {
		socket = collaborationSocket();
		socket.onopen = async () => {
			chatConnection = 'online';
			await recoverChat(chatId).catch(() => undefined);
			socket?.send(JSON.stringify({ type: 'authenticate', token: token() }));
		};
		socket.onmessage = async ({ data }) => {
			const event = JSON.parse(data);
			if (event.type === 'authenticated') { selfId = event.user.id; socket?.send(JSON.stringify({ type: 'join_chat', chat_id: chatId })); }
			if (event.type === 'message.created') {
				upsertMessage(event.message);
				await markChatRead(token(), chatId).catch(() => undefined);
				[notifications, unread] = await Promise.all([listNotifications(token()).catch(() => notifications), getUnread(token()).catch(() => unread)]);
			}
			if (event.type === 'message.state') {
				const current = messages.find((item) => item.id === event.message_id);
				if (current) upsertMessage({ ...current, content: event.content, status: event.status });
			}
			if (event.type === 'message.delta') {
				const current = messages.find((item) => item.id === event.message_id);
				if (current) upsertMessage({ ...current, content: current.content + event.delta, status: 'streaming' });
			}
			if (['message.completed', 'message.failed', 'message.cancelled'].includes(event.type)) {
				const current = messages.find((item) => item.id === event.message_id);
				if (current) upsertMessage({ ...current, content: event.content, status: event.type.replace('message.', '') });
			}
			if (event.type === 'presence') presence = event.users;
			if (event.type === 'typing') typing = event.users.filter((item: any) => item.user_id !== selfId);
			if (event.type === 'reaction.changed') getReactions(token(), event.message_id).then((value) => reactions = { ...reactions, [event.message_id]: value });
		};
		socket.onclose = () => {
			if (heartbeat) clearInterval(heartbeat); heartbeat = null;
			if (selectedChat?.id === chatId) { chatConnection = 'reconnecting'; reconnect = setTimeout(() => connectSocket(chatId), 1500); }
		};
		heartbeat = setInterval(() => { if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'heartbeat' })); }, 20000);
	}

	async function toggleReaction(message: any, emoji: string) {
		try {
			const mine = (reactions[message.id] ?? []).some((item) => item.user_id === selfId && item.emoji === emoji);
			if (mine) await removeReaction(token(), message.id, emoji); else await addReaction(token(), message.id, emoji);
			reactions = { ...reactions, [message.id]: await getReactions(token(), message.id) };
		} catch (error) { toast.error(`${error}`); }
	}

	function reactionCount(messageId: string, emoji: string) {
		return (reactions[messageId] ?? []).filter((item) => item.emoji === emoji).length;
	}

	function reactedByMe(messageId: string, emoji: string) {
		return (reactions[messageId] ?? []).some((item) => item.user_id === selfId && item.emoji === emoji);
	}

	async function uploadFiles(list: FileList | null) {
		if (!list?.length || !project) return;
		for (const file of Array.from(list)) {
			try { await uploadProjectFile(token(), project.id, file); }
			catch (error) { toast.error(`${error}`); }
		}
		files = await listFiles(token(), project.id).catch(() => files);
	}

	async function upload(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		await uploadFiles(input.files);
		input.value = '';
	}

	async function onFileDrop(event: DragEvent) {
		fileDragOver = false;
		if (!canWrite() || archived) return;
		await uploadFiles(event.dataTransfer?.files ?? null);
	}

	function removeFile(item: any) {
		dialog = {
			kind: 'confirm',
			title: 'Remove file',
			message: `${item.original_name} will be removed from this project for everyone.`,
			confirmLabel: 'Remove',
			danger: true,
			run: async () => {
				await deleteProjectFile(token(), item.id);
				files = files.filter((file) => file.id !== item.id);
			}
		};
	}

	function editProject() {
		dialog = {
			kind: 'input',
			title: 'Rename project',
			label: 'Project name',
			value: project.name,
			confirmLabel: 'Save',
			run: async (value: string) => {
				await renameProject(token(), project.id, value, project.version);
				await selectProject(project);
			}
		};
	}

	function toggleArchive() {
		const restoring = archived;
		dialog = {
			kind: 'confirm',
			title: restoring ? 'Restore project' : 'Archive project',
			message: restoring
				? 'Members will be able to post and upload again.'
				: 'The project becomes read-only for everyone. You can restore it at any time.',
			confirmLabel: restoring ? 'Restore' : 'Archive',
			run: async () => {
				await archiveProject(token(), project.id, project.version, restoring);
				await loadProjects();
				await selectProject(project);
			}
		};
	}

	function transfer() {
		const candidates = members.filter((member: any) => member.role !== 'owner');
		dialog = {
			kind: 'select',
			title: 'Transfer ownership',
			label: 'New owner',
			message: 'You keep access to the project, but the new owner takes over its settings.',
			options: candidates.map((member: any) => ({
				value: member.email,
				label: `${member.display_name || member.email} · ${member.email}`
			})),
			value: candidates[0]?.email ?? '',
			confirmLabel: 'Transfer',
			run: async (value: string) => {
				await transferOwnership(token(), project.id, value, project.version);
				await selectProject(project);
			}
		};
	}

	function confirmRemoveMember(member: any) {
		dialog = {
			kind: 'confirm',
			title: 'Remove member',
			message: `${member.display_name || member.email} will lose access to this project.`,
			confirmLabel: 'Remove',
			danger: true,
			run: async () => {
				await removeMember(token(), project.id, member.email);
				await selectProject(project);
			}
		};
	}

	async function runDialog(value?: string) {
		const current = dialog;
		if (!current) return;
		try {
			await current.run(value ?? current.value);
			dialog = null;
		} catch (error) {
			toast.error(`${error}`);
		}
	}

	async function openNotification(item: any) {
		showNotifications = false;
		if (!item.read_at) await readNotification(token(), item.id).catch(() => undefined);
		notifications = await listNotifications(token()); unread = await getUnread(token());
		if (item.project_id) { const target = projects.find((value) => value.id === item.project_id); if (target) await selectProject(target); }
		if (item.chat_id && project) { const chat = project.chats.find((value: any) => value.id === item.chat_id); if (chat) await selectChat(chat); }
	}

	function mentionParts(content: string) {
		const aliases = new Set((project?.members ?? []).flatMap((member: any) => [member.email.toLowerCase(), member.email.split('@')[0].toLowerCase(), member.display_name?.split(' ')[0]?.toLowerCase()].filter(Boolean)));
		return content.split(/(@[A-Za-z0-9._+\-@]+)/g).map((text) => ({ text, mention: text.startsWith('@') && aliases.has(text.slice(1).toLowerCase()) }));
	}

	function sendTyping() {
		if (!socket || socket.readyState !== WebSocket.OPEN || !canWrite()) return;
		const now = Date.now();
		if (now - typingSentAt > 1500) { socket.send(JSON.stringify({ type: 'typing', active: true })); typingSentAt = now; }
		if (typingStop) clearTimeout(typingStop);
		typingStop = setTimeout(() => socket?.readyState === WebSocket.OPEN && socket.send(JSON.stringify({ type: 'typing', active: false })), 2500);
	}

	function closeSocket() {
		if (reconnect) clearTimeout(reconnect); reconnect = null;
		if (heartbeat) clearInterval(heartbeat); heartbeat = null;
		if (typingStop) clearTimeout(typingStop); typingStop = null;
		if (socket) { socket.onclose = null; socket.close(); } socket = null;
		chatConnection = 'online';
	}

	function closeProjectSocket() {
		if (projectReconnect) clearTimeout(projectReconnect); projectReconnect = null;
		if (projectHeartbeat) clearInterval(projectHeartbeat); projectHeartbeat = null;
		if (projectUpdates) { projectUpdates.onclose = null; projectUpdates.close(); }
		projectUpdates = null;
	}

	async function submitProject() {
		if (!projectName.trim()) return;
		try {
			const created = await createProject(token(), projectName);
			projectName = ''; showNewProject = false;
			await loadProjects(); await selectProject(created);
		} catch (error) { toast.error(`${error}`); }
	}

	async function submitChat() {
		if (!chatTitle.trim() || !project) return;
		try {
			const chat = await createChat(token(), project.id, chatTitle);
			chatTitle = ''; showNewChat = false;
			await selectProject(project); await selectChat(chat);
		} catch (error) { toast.error(`${error}`); }
	}

	async function submitMember() {
		if (!memberEmail.trim() || !project) return;
		try {
			await addMember(token(), project.id, { email: memberEmail, role: memberRole });
			memberEmail = ''; showAddMember = false;
			await selectProject(project);
		} catch (error) { toast.error(`${error}`); }
	}

	async function changeRole(member: any, role: string) {
		try { await updateMember(token(), project.id, member.email, role, member.version); await selectProject(project); }
		catch (error) { toast.error(`${error}`); }
	}

	async function submitMessage() {
		const content = prompt.trim(); if (!content || !selectedChat || sending) return;
		prompt = ''; sending = true;
		try {
			if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'typing', active: false }));
			const result = await sendMessage(token(), selectedChat.id, content);
			upsertMessage(result.message); if (result.assistant_message) upsertMessage({ ...result.assistant_message, ai_job_id: result.ai_job_id });
		} catch (error) { prompt = content; toast.error(`${error}`); }
		finally { sending = false; }
	}

	function composerKeydown(event: KeyboardEvent) {
		if (event.key === 'Enter' && !event.shiftKey) {
			event.preventDefault();
			submitMessage();
		}
	}

	/** Grow the composer with its content, up to the CSS max-height. */
	function autosize(event: Event) {
		const element = event.currentTarget as HTMLTextAreaElement;
		element.style.height = 'auto';
		element.style.height = `${element.scrollHeight}px`;
	}

	$: if (!prompt && typeof document !== 'undefined') {
		const element = document.getElementById('ctc-shared-composer') as HTMLTextAreaElement | null;
		if (element) element.style.height = 'auto';
	}

	async function controlAi(message: any) {
		if (!message.ai_job_id) return;
		try {
			if (['pending', 'streaming'].includes(message.status)) await cancelAiJob(token(), message.ai_job_id);
			else await retryAiJob(token(), message.ai_job_id);
			await recoverChat(selectedChat.id);
		} catch (error) { toast.error(`${error}`); }
	}

	async function openTab(next: typeof tab) {
		tab = next;
		if (next === 'activity' && project) activity = await getActivity(token(), project.id).catch(() => activity);
		if (next === 'insights' && isAdmin && !analytics) analytics = await getCollaborationAnalytics(token()).catch(() => null);
	}

	function closeOverlays() {
		showNotifications = false;
		showProjectMenu = false;
	}

	onMount(() => {
		loadProjects().catch((error) => toast.error(`${error}`)).finally(() => loading = false);
		return () => { closeSocket(); closeProjectSocket(); };
	});
</script>

<svelte:head><title>Shared Projects · CTC-ARCH AI</title></svelte:head>
<svelte:window on:keydown={(e) => { if (e.key === 'Escape') { closeOverlays(); dialog = null; } }} />

<div class="ctc-collab">
	<!-- ================= Page header ================= -->
	<PageHeader eyebrow="Collaboration" title="Shared Projects">
		<svelte:fragment slot="status">
			{#if selectedChat}
				<span class="ctc-status" data-state={chatConnection === 'online' ? 'live' : 'reconnecting'}>
					<span class="ctc-status-dot"></span>
					{chatConnection === 'online' ? 'Live' : 'Reconnecting…'}
				</span>
			{/if}
		</svelte:fragment>

		<svelte:fragment slot="actions">
			<button
				class="ctc-icon-btn lg:hidden"
				aria-label="Show projects"
				aria-pressed={railOpen}
				on:click={() => (railOpen = !railOpen)}
			>
				<Icon name="list" size={16} />
			</button>

			<div class="relative">
				<button
					class="ctc-icon-btn"
					aria-label="Notifications"
					aria-expanded={showNotifications}
					on:click={() => { showNotifications = !showNotifications; showProjectMenu = false; }}
				>
					<Icon name="bell" size={16} />
					{#if unread.notifications}
						<span class="ctc-count ctc-count-alert absolute -right-1 -top-1">{unread.notifications}</span>
					{/if}
				</button>

				{#if showNotifications}
					<div class="ctc-notifications ctc-pop absolute right-0 top-full z-30 mt-2" role="menu">
						<div class="ctc-menu-label">Notifications</div>
						{#if notifications.length}
							{#each notifications as item (item.id)}
								<button
									class="ctc-notification"
									data-unread={!item.read_at}
									on:click={() => openNotification(item)}
								>
									<div class="ctc-notification-title">{notificationSentence(item)}</div>
									<div class="ctc-notification-time" title={exactTime(item.created_at)}>
										{relativeTime(item.created_at)}
									</div>
								</button>
							{/each}
						{:else}
							<div class="ctc-empty ctc-empty-compact">
								<div class="ctc-empty-title">You are all caught up</div>
							</div>
						{/if}
					</div>
				{/if}
			</div>

			<button class="ctc-btn ctc-btn-primary" on:click={() => (showNewProject = true)}>
				<Icon name="plus" size={14} strokeWidth={2} />
				New project
			</button>
		</svelte:fragment>
	</PageHeader>

	{#if showNotifications || showProjectMenu}
		<!-- Click-away layer for the header and project dropdowns. -->
		<div class="fixed inset-0 z-20" role="presentation" on:click={closeOverlays}></div>
	{/if}

	{#if loading}
		<!-- ================= Loading ================= -->
		<div class="ctc-collab-body">
			<aside class="ctc-collab-rail hidden lg:flex">
				<div class="ctc-collab-rail-head"><div class="ctc-skeleton h-3 w-20"></div></div>
				<div class="ctc-collab-rail-scroll space-y-2">
					{#each Array(5) as _}
						<div class="ctc-skeleton h-12 w-full"></div>
					{/each}
				</div>
			</aside>
			<div class="ctc-collab-main">
				<div class="ctc-collab-project-header" style="padding-bottom: 16px">
					<div class="ctc-skeleton h-6 w-56"></div>
					<div class="ctc-skeleton mt-3 h-3 w-80"></div>
				</div>
				<div class="ctc-collab-content">
					<div class="ctc-collab-overview">
						{#each Array(3) as _}<div class="ctc-skeleton h-20 w-full"></div>{/each}
					</div>
				</div>
			</div>
		</div>
	{:else}
		<div class="ctc-collab-body">
			<!-- ================= Project rail ================= -->
			<aside class="ctc-collab-rail {railOpen ? 'flex' : 'hidden lg:flex'}">
				<div class="ctc-collab-rail-head">
					<span class="ctc-panel-heading">Projects</span>
					<span class="ctc-count">{projects.length}</span>
				</div>

				{#if projects.length > 6}
					<div class="px-2 pt-2">
						<div class="ctc-search">
							<Icon name="search" />
							<input class="ctc-field" type="search" placeholder="Filter projects" bind:value={projectQuery} aria-label="Filter projects" />
						</div>
					</div>
				{/if}

				<div class="ctc-collab-rail-scroll">
					{#if projects.length}
						{#each projects.filter((item) => !projectQuery.trim() || item.name.toLowerCase().includes(projectQuery.trim().toLowerCase())) as item (item.id)}
							<button
								class="ctc-collab-project"
								data-active={project?.id === item.id}
								on:click={() => selectProject(item)}
							>
								<div class="flex items-start justify-between gap-2">
									<span class="ctc-collab-project-name ctc-truncate">{item.name}</span>
									{#if unread.projects[item.id]}
										<span class="ctc-count ctc-count-alert mt-0.5">{unread.projects[item.id]}</span>
									{/if}
								</div>
								<div class="ctc-collab-project-meta">
									<span class="capitalize">{item.current_user_role}</span>
									<span class="ctc-collab-project-meta-dot"></span>
									<span title={exactTime(item.updated_at)}>{relativeTime(item.updated_at)}</span>
									{#if item.archived_at}
										<span class="ctc-collab-project-meta-dot"></span>
										<span>Archived</span>
									{/if}
								</div>
							</button>
						{/each}
					{:else}
						<div class="ctc-empty ctc-empty-compact">
							<div class="ctc-empty-title">No projects yet</div>
							<p class="ctc-empty-text">Create a shared project to work with colleagues.</p>
						</div>
					{/if}
				</div>
			</aside>

			<!-- ================= Project workspace ================= -->
			<section class="ctc-collab-main">
				{#if !project}
					<div class="ctc-collab-content">
						<div class="ctc-panel">
							<div class="ctc-empty">
								<div class="ctc-empty-icon"><Icon name="shared" size={18} /></div>
								<div class="ctc-empty-title">No shared project selected</div>
								<p class="ctc-empty-text">
									Shared projects give a team one place for chats, files and decisions, with owner,
									editor and viewer access.
								</p>
								<div class="ctc-empty-actions">
									<button class="ctc-btn ctc-btn-primary" on:click={() => (showNewProject = true)}>
										<Icon name="plus" size={14} strokeWidth={2} />
										Create a shared project
									</button>
								</div>
							</div>
						</div>
					</div>
				{:else}
					<!-- Project header -->
					<div class="ctc-collab-project-header">
						<div class="flex flex-wrap items-start justify-between gap-3">
							<div class="min-w-0 flex-1">
								<div class="flex flex-wrap items-center gap-2">
									<h2 class="ctc-collab-project-title">{project.name}</h2>
									<span class="ctc-badge ctc-badge-accent capitalize">{project.current_user_role}</span>
									{#if archived}
										<span class="ctc-badge ctc-badge-warning">Archived</span>
									{/if}
								</div>
								<div class="ctc-collab-project-sub">
									<span><Icon name="users" size={12} /> {members.length} {members.length === 1 ? 'member' : 'members'}</span>
									<span><Icon name="chats" size={12} /> {chats.length} {chats.length === 1 ? 'shared chat' : 'shared chats'}</span>
									<span><Icon name="file" size={12} /> {files.length} {files.length === 1 ? 'file' : 'files'}</span>
									<span title={exactTime(project.updated_at)}>Updated {relativeTime(project.updated_at)}</span>
								</div>
							</div>

							<div class="flex items-center gap-3">
								{#if projectPresence.length}
									<div class="ctc-avatar-stack" aria-label={`${projectPresence.length} viewing this project`}>
										{#each projectPresence.slice(0, 5) as person}
											<span class="ctc-avatar ctc-avatar-online" title={`${person.name} is viewing this project`}>
												{initials(person.name)}
											</span>
										{/each}
										{#if projectPresence.length > 5}
											<span class="ctc-avatar ctc-avatar-soft" title="More viewers">+{projectPresence.length - 5}</span>
										{/if}
									</div>
								{/if}

								{#if isOwner()}
									<div class="relative">
										<button
											class="ctc-btn ctc-btn-secondary"
											aria-label="Project actions"
											aria-expanded={showProjectMenu}
											on:click={() => { showProjectMenu = !showProjectMenu; showNotifications = false; }}
										>
											Manage
											<Icon name="chevronDown" size={13} />
										</button>
										{#if showProjectMenu}
											<div class="ctc-pop ctc-menu absolute right-0 z-30 mt-1.5" role="menu">
												<button class="ctc-menu-item" on:click={() => { showProjectMenu = false; editProject(); }}>
													<Icon name="edit" size={14} /> Rename project
												</button>
												<button class="ctc-menu-item" on:click={() => { showProjectMenu = false; transfer(); }} disabled={members.length < 2}>
													<Icon name="users" size={14} /> Transfer ownership
												</button>
												<hr class="ctc-divider my-1" />
												<button class="ctc-menu-item {archived ? '' : 'ctc-menu-item-danger'}" on:click={() => { showProjectMenu = false; toggleArchive(); }}>
													<Icon name="archive" size={14} />
													{archived ? 'Restore project' : 'Archive project'}
												</button>
											</div>
										{/if}
									</div>
								{/if}
							</div>
						</div>

						{#if archived}
							<div class="ctc-alert ctc-alert-warning mt-3">
								<span>
									This project is archived and read-only.
									{isOwner() ? 'Restore it from Manage to continue working.' : 'Ask the owner to restore it.'}
								</span>
							</div>
						{:else if !canWrite()}
							<div class="ctc-alert ctc-alert-info mt-3">
								<span>You have viewer access. You can read everything here but cannot post or upload.</span>
							</div>
						{/if}

						<!-- Project navigation -->
						<div class="ctc-tabs" role="tablist" aria-label="Project sections">
							<button class="ctc-tab" role="tab" aria-selected={tab === 'overview'} on:click={() => openTab('overview')}>
								Overview
							</button>
							<button class="ctc-tab" role="tab" aria-selected={tab === 'chats'} on:click={() => openTab('chats')}>
								Chats <span class="ctc-tab-count">{chats.length}</span>
							</button>
							<button class="ctc-tab" role="tab" aria-selected={tab === 'files'} on:click={() => openTab('files')}>
								Files <span class="ctc-tab-count">{files.length}</span>
							</button>
							<button class="ctc-tab" role="tab" aria-selected={tab === 'members'} on:click={() => openTab('members')}>
								Members <span class="ctc-tab-count">{members.length}</span>
							</button>
							<button class="ctc-tab" role="tab" aria-selected={tab === 'activity'} on:click={() => openTab('activity')}>
								Activity
							</button>
							{#if isAdmin}
								<button class="ctc-tab" role="tab" aria-selected={tab === 'insights'} on:click={() => openTab('insights')}>
									Insights
								</button>
							{/if}
						</div>
					</div>

					<!-- ================= Overview ================= -->
					{#if tab === 'overview'}
						<div class="ctc-collab-scroll">
							<div class="ctc-collab-content">
								<div class="ctc-collab-overview">
									<div class="ctc-stat">
										<div class="ctc-stat-label">Shared chats</div>
										<div class="ctc-stat-value">{chats.length}</div>
										<div class="ctc-stat-note">
											{#if unread.projects[project.id]}{unread.projects[project.id]} unread{:else}All read{/if}
										</div>
									</div>
									<div class="ctc-stat">
										<div class="ctc-stat-label">Files</div>
										<div class="ctc-stat-value">{files.length}</div>
										<div class="ctc-stat-note">
											{#if files[0]}Latest {relativeTime(files[0].created_at)}{:else}None uploaded{/if}
										</div>
									</div>
									<div class="ctc-stat">
										<div class="ctc-stat-label">Team</div>
										<div class="ctc-stat-value">{members.length}</div>
										<div class="ctc-stat-note">
											{members.filter((m) => m.role === 'owner').length} owner ·
											{members.filter((m) => m.role === 'editor').length} editors ·
											{members.filter((m) => m.role === 'viewer').length} viewers
										</div>
									</div>
								</div>

								<div class="ctc-home-columns" style="margin-top: 20px">
									<section class="ctc-section" style="margin-top: 0">
										<div class="ctc-section-head">
											<h3 class="ctc-section-title">Recent shared chats</h3>
											<button class="ctc-section-link" on:click={() => openTab('chats')}>All chats</button>
										</div>
										<div class="ctc-panel">
											{#if chats.length}
												{#each [...chats].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()).slice(0, 5) as chat (chat.id)}
													<button class="ctc-row ctc-row-compact w-full text-start" on:click={() => selectChat(chat)}>
														<span class="ctc-avatar ctc-avatar-sm ctc-avatar-soft"><Icon name="chats" size={12} /></span>
														<span class="min-w-0 flex-1">
															<span class="ctc-row-title ctc-truncate block">{chat.title}</span>
														</span>
														{#if unread.chats[chat.id]}
															<span class="ctc-count ctc-count-alert">{unread.chats[chat.id]}</span>
														{/if}
														<span class="ctc-row-meta" title={exactTime(chat.updated_at)}>{relativeTime(chat.updated_at)}</span>
													</button>
												{/each}
											{:else}
												<div class="ctc-empty ctc-empty-compact">
													<div class="ctc-empty-title">No shared chats yet</div>
													{#if canWrite() && !archived}
														<div class="ctc-empty-actions">
															<button class="ctc-btn ctc-btn-secondary ctc-btn-sm" on:click={() => { openTab('chats'); showNewChat = true; }}>
																New shared chat
															</button>
														</div>
													{/if}
												</div>
											{/if}
										</div>
									</section>

									<section class="ctc-section" style="margin-top: 0">
										<div class="ctc-section-head">
											<h3 class="ctc-section-title">Recent files</h3>
											<button class="ctc-section-link" on:click={() => openTab('files')}>All files</button>
										</div>
										<div class="ctc-panel">
											{#if files.length}
												{#each files.slice(0, 5) as item (item.id)}
													<div class="ctc-row ctc-row-compact">
														<span class="ctc-avatar ctc-avatar-sm ctc-avatar-soft"><Icon name="file" size={12} /></span>
														<span class="min-w-0 flex-1">
															<span class="ctc-row-title ctc-truncate block">{item.original_name}</span>
															<span class="ctc-row-meta">{item.uploaded_by_name ?? 'Unknown'}{#if item.size_bytes} · {fileSize(item.size_bytes)}{/if}</span>
														</span>
														<button class="ctc-icon-btn ctc-icon-btn-sm" aria-label="Download" on:click={() => downloadProjectFile(token(), item).catch((error) => toast.error(`${error}`))}>
															<Icon name="download" size={14} />
														</button>
													</div>
												{/each}
											{:else}
												<div class="ctc-empty ctc-empty-compact">
													<div class="ctc-empty-title">No project files</div>
												</div>
											{/if}
										</div>
									</section>
								</div>

								<div class="ctc-home-columns" style="margin-top: 20px">
									<section class="ctc-section" style="margin-top: 0">
										<div class="ctc-section-head">
											<h3 class="ctc-section-title">Team</h3>
											<button class="ctc-section-link" on:click={() => openTab('members')}>Manage members</button>
										</div>
										<div class="ctc-panel">
											{#each members as member (member.email)}
												<div class="ctc-row ctc-row-compact">
													<span class="ctc-avatar ctc-avatar-sm">{initials(member.display_name || member.email)}</span>
													<span class="min-w-0 flex-1">
														<span class="ctc-row-title ctc-truncate block">{member.display_name || member.email}</span>
													</span>
													<span class="ctc-badge capitalize">{member.role}</span>
												</div>
											{/each}
										</div>
									</section>

									<section class="ctc-section" style="margin-top: 0">
										<div class="ctc-section-head">
											<h3 class="ctc-section-title">Latest activity</h3>
											<button class="ctc-section-link" on:click={() => openTab('activity')}>Full activity</button>
										</div>
										<div class="ctc-panel" style="padding: 12px 16px 4px">
											{#if activity.length}
												<div class="ctc-timeline">
													{#each activity.slice(0, 5) as event (event.id)}
														<div class="ctc-timeline-item" data-tone={activityTone(event.action)}>
															<div class="ctc-timeline-text"><strong>{event.actor_name}</strong> {activitySentence(event)}</div>
															<div class="ctc-timeline-time" title={exactTime(event.created_at)}>{relativeTime(event.created_at)}</div>
														</div>
													{/each}
												</div>
											{:else}
												<div class="ctc-empty ctc-empty-compact"><div class="ctc-empty-title">No activity yet</div></div>
											{/if}
										</div>
									</section>
								</div>
							</div>
						</div>

					<!-- ================= Chats ================= -->
					{:else if tab === 'chats'}
						{#if selectedChat}
							<div class="ctc-thread-header">
								<div class="flex min-w-0 items-center gap-2">
									<button class="ctc-btn ctc-btn-ghost ctc-btn-sm" on:click={() => { closeSocket(); selectedChat = null; }}>
										<Icon name="chevronLeft" size={14} />
										All chats
									</button>
									<span class="ctc-thread-title">{selectedChat.title}</span>
								</div>
								<div class="flex items-center gap-3">
									<span class="ctc-status sm:hidden" data-state={chatConnection === 'online' ? 'live' : 'reconnecting'}>
										<span class="ctc-status-dot"></span>
									</span>
									<div class="ctc-avatar-stack" aria-label={`${presence.length} people in this chat`}>
										{#each presence.slice(0, 5) as person}
											<span class="ctc-avatar ctc-avatar-sm ctc-avatar-online" title={`${person.name} is online`}>
												{initials(person.name)}
											</span>
										{/each}
									</div>
								</div>
							</div>

							<div bind:this={messageList} class="ctc-collab-scroll">
								<div class="ctc-collab-content flex flex-col gap-5">
									{#if !messages.length}
										<div class="ctc-empty">
											<div class="ctc-empty-icon"><Icon name="chats" size={18} /></div>
											<div class="ctc-empty-title">No messages yet</div>
											<p class="ctc-empty-text">
												Everyone in this project sees the same messages, in the same order.
											</p>
										</div>
									{/if}

									{#each messages as message (message.id)}
										<article class="ctc-msg">
											{#if message.role === 'assistant'}
												<span class="ctc-avatar ctc-avatar-accent" title="CTC ARCH AI">AI</span>
											{:else}
												<span class="ctc-avatar" title={message.sender_email ?? message.sender_name}>
													{initials(message.sender_name)}
												</span>
											{/if}

											<div class="ctc-msg-body">
												<div class="ctc-msg-head">
													<span class="ctc-msg-author">
														{message.role === 'assistant' ? 'CTC ARCH AI' : message.sender_name}
													</span>
													<span class="ctc-msg-time" title={exactTime(message.created_at)}>
														{relativeTime(message.created_at)}
													</span>
													{#if message.role === 'assistant' && message.status === 'streaming'}
														<span class="ctc-typing">
															<span class="ctc-typing-dots"><span></span><span></span><span></span></span>
															Generating
														</span>
													{:else if message.role === 'assistant' && message.status === 'pending'}
														<span class="ctc-badge">Queued</span>
													{:else if message.role === 'assistant' && message.status === 'failed'}
														<span class="ctc-badge ctc-badge-danger">Failed</span>
													{:else if message.role === 'assistant' && message.status === 'cancelled'}
														<span class="ctc-badge">Cancelled</span>
													{/if}
												</div>

												{#if message.role === 'assistant'}
													<div class="ctc-msg-ai">
														{#if message.status === 'pending' && !message.content}
															<div class="flex flex-col gap-2 py-1">
																<div class="ctc-skeleton h-3 w-4/5"></div>
																<div class="ctc-skeleton h-3 w-3/5"></div>
															</div>
														{:else}
															<div class="markdown-prose">
																<Markdown id={message.id} content={message.content || ''} />
															</div>
														{/if}
													</div>
												{:else}
													<div class="ctc-msg-text">
														{#each mentionParts(message.content) as part}
															{#if part.mention}
																<span class="ctc-mention">{part.text}</span>
															{:else}{part.text}{/if}
														{/each}
													</div>
												{/if}

												<div class="flex flex-wrap items-center gap-3">
													<div class="ctc-reactions">
														{#each REACTIONS as emoji}
															{@const count = reactionCount(message.id, emoji)}
															<button
																class="ctc-reaction"
																data-mine={reactedByMe(message.id, emoji)}
																data-empty={count === 0}
																aria-label={`React ${emoji}`}
																on:click={() => toggleReaction(message, emoji)}
															>
																<span aria-hidden="true">{emoji}</span>
																{#if count}<span>{count}</span>{/if}
															</button>
														{/each}
													</div>

													{#if message.role === 'assistant' && message.ai_job_id && canWrite() && ['pending', 'streaming', 'failed', 'cancelled'].includes(message.status)}
														<button class="ctc-btn ctc-btn-link ctc-btn-sm" style="margin-top: 8px" on:click={() => controlAi(message)}>
															{['pending', 'streaming'].includes(message.status) ? 'Cancel generation' : 'Retry generation'}
														</button>
													{/if}
												</div>
											</div>
										</article>
									{/each}
								</div>
							</div>

							<div style="border-top: 1px solid var(--ctc-line); background: var(--ctc-surface);">
								<div class="ctc-collab-content" style="padding-top: 12px; padding-bottom: 12px">
									<div class="mb-1.5 h-4">
										{#if typing.length}
											<span class="ctc-typing">
												<span class="ctc-typing-dots"><span></span><span></span><span></span></span>
												{typing.map((person) => person.name).join(', ')}
												{typing.length === 1 ? 'is' : 'are'} typing
											</span>
										{/if}
									</div>

									{#if canWrite() && !archived}
										<form class="ctc-composer" on:submit|preventDefault={submitMessage}>
											<textarea
												id="ctc-shared-composer"
												rows="1"
												bind:value={prompt}
												on:input={sendTyping}
												on:input={autosize}
												on:keydown={composerKeydown}
												placeholder="Message the shared chat — use @name to mention a colleague"
												aria-label="Shared chat message"
											></textarea>
											<button class="ctc-send" type="submit" disabled={sending || !prompt.trim()} aria-label="Send message">
												<Icon name="send" size={16} strokeWidth={1.8} />
											</button>
										</form>
										<p class="mt-1.5 text-[11px]" style="color: var(--ctc-text-4)">
											Enter to send · Shift + Enter for a new line · Messages starting with a question are answered by CTC ARCH AI for everyone
										</p>
									{:else}
										<div class="ctc-alert">
											<span>
												{archived
													? 'This project is archived, so the chat is read-only.'
													: 'Viewers can read this chat but cannot send messages.'}
											</span>
										</div>
									{/if}
								</div>
							</div>
						{:else}
							<div class="ctc-collab-scroll">
								<div class="ctc-collab-content">
									<div class="ctc-section-head">
										<h3 class="ctc-section-title">Shared chats</h3>
										{#if canWrite() && !archived}
											<button class="ctc-btn ctc-btn-primary ctc-btn-sm" on:click={() => (showNewChat = !showNewChat)}>
												<Icon name="plus" size={13} strokeWidth={2} />
												New shared chat
											</button>
										{/if}
									</div>

									{#if showNewChat && canWrite() && !archived}
										<form class="ctc-panel mb-4" style="padding: 16px" on:submit|preventDefault={submitChat}>
											<label class="ctc-label" for="new-chat-title">Chat title</label>
											<input
												id="new-chat-title"
												class="ctc-field"
												bind:value={chatTitle}
												placeholder="e.g. BOQ review — Level 3"
											/>
											<div class="mt-3 flex gap-2">
												<button class="ctc-btn ctc-btn-primary" type="submit" disabled={!chatTitle.trim()}>
													Create chat
												</button>
												<button class="ctc-btn ctc-btn-secondary" type="button" on:click={() => (showNewChat = false)}>
													Cancel
												</button>
											</div>
										</form>
									{/if}

									{#if chats.length}
										<div class="ctc-panel">
											{#each chats as chat (chat.id)}
												<button class="ctc-row w-full text-start" on:click={() => selectChat(chat)}>
													<span class="ctc-avatar ctc-avatar-soft"><Icon name="chats" size={14} /></span>
													<span class="min-w-0 flex-1">
														<span class="ctc-row-title block ctc-truncate">{chat.title}</span>
														<span class="ctc-row-meta block" title={exactTime(chat.updated_at)}>
															Updated {relativeTime(chat.updated_at)}
														</span>
													</span>
													{#if unread.chats[chat.id]}
														<span class="ctc-count ctc-count-alert">{unread.chats[chat.id]}</span>
													{/if}
													<Icon name="chevronRight" size={14} className="ctc-faint" />
												</button>
											{/each}
										</div>
									{:else}
										<div class="ctc-panel">
											<div class="ctc-empty">
												<div class="ctc-empty-icon"><Icon name="chats" size={18} /></div>
												<div class="ctc-empty-title">No shared chats yet</div>
												<p class="ctc-empty-text">
													Start a shared chat so the whole project team sees the same conversation
													and the same AI answers.
												</p>
											</div>
										</div>
									{/if}
								</div>
							</div>
						{/if}

					<!-- ================= Files ================= -->
					{:else if tab === 'files'}
						<div class="ctc-collab-scroll">
							<div
								class="ctc-collab-content"
								role="region"
								aria-label="Project files"
								on:dragover|preventDefault={() => (fileDragOver = true)}
								on:dragleave={() => (fileDragOver = false)}
								on:drop|preventDefault={onFileDrop}
							>
								{#if canWrite() && !archived}
									<label class="ctc-dropzone mb-4" data-over={fileDragOver}>
										<Icon name="upload" size={18} />
										<span class="ctc-dropzone-title">Drop files here, or browse</span>
										<span>Shared with every member of this project. Up to 25 MB per file.</span>
										<input class="hidden" type="file" multiple on:change={upload} />
									</label>
								{/if}

								{#if files.length}
									<div class="ctc-panel">
										<div class="ctc-table-wrap">
											<table class="ctc-table">
												<thead>
													<tr>
														<th scope="col">File</th>
														<th scope="col">Uploaded by</th>
														<th scope="col">Date</th>
														<th scope="col" class="ctc-th-num">Size</th>
														<th scope="col"><span class="sr-only">Actions</span></th>
													</tr>
												</thead>
												<tbody>
													{#each files as item (item.id)}
														<tr>
															<td>
																<div class="flex items-center gap-2 min-w-0">
																	<Icon name="file" size={14} className="ctc-faint" />
																	<span class="ctc-truncate" style="max-width: 28rem" title={item.original_name}>{item.original_name}</span>
																</div>
															</td>
															<td class="ctc-td-muted">{item.uploaded_by_name ?? 'Unknown'}</td>
															<td class="ctc-td-muted" title={exactTime(item.created_at)}>{relativeTime(item.created_at)}</td>
															<td class="ctc-td-num ctc-td-muted">{item.size_bytes ? fileSize(item.size_bytes) : '—'}</td>
															<td class="ctc-td-num">
																<div class="ctc-row-actions justify-end">
																	<button class="ctc-btn ctc-btn-ghost ctc-btn-sm" on:click={() => downloadProjectFile(token(), item).catch((error) => toast.error(`${error}`))}>
																		<Icon name="download" size={13} />
																		Download
																	</button>
																	{#if canWrite() && !archived}
																		<button class="ctc-btn ctc-btn-danger ctc-btn-sm" on:click={() => removeFile(item)}>Remove</button>
																	{/if}
																</div>
															</td>
														</tr>
													{/each}
												</tbody>
											</table>
										</div>
									</div>
								{:else}
									<div class="ctc-panel">
										<div class="ctc-empty">
											<div class="ctc-empty-icon"><Icon name="file" size={18} /></div>
											<div class="ctc-empty-title">No project files</div>
											<p class="ctc-empty-text">
												Drawings, specifications and reports uploaded here stay inside this project.
											</p>
										</div>
									</div>
								{/if}
							</div>
						</div>

					<!-- ================= Members ================= -->
					{:else if tab === 'members'}
						<div class="ctc-collab-scroll">
							<div class="ctc-collab-content">
								<div class="ctc-section-head">
									<h3 class="ctc-section-title">Members and access</h3>
									{#if isOwner() && !archived}
										<button class="ctc-btn ctc-btn-primary ctc-btn-sm" on:click={() => (showAddMember = !showAddMember)}>
											<Icon name="plus" size={13} strokeWidth={2} />
											Add member
										</button>
									{/if}
								</div>

								{#if showAddMember && isOwner() && !archived}
									<form class="ctc-panel mb-4" style="padding: 16px" on:submit|preventDefault={submitMember}>
										<div class="grid gap-3 sm:grid-cols-[minmax(0,1fr)_160px]">
											<div>
												<label class="ctc-label" for="member-email">Work email</label>
												<input
													id="member-email"
													class="ctc-field"
													type="email"
													bind:value={memberEmail}
													placeholder="colleague@ctc-arch.com"
												/>
											</div>
											<div>
												<label class="ctc-label" for="member-role">Access</label>
												<select id="member-role" class="ctc-field" bind:value={memberRole}>
													<option value="editor">Editor</option>
													<option value="viewer">Viewer</option>
												</select>
											</div>
										</div>
										<p class="ctc-help">Editors can post and upload. Viewers can read everything.</p>
										<div class="mt-3 flex gap-2">
											<button class="ctc-btn ctc-btn-primary" type="submit" disabled={!memberEmail.trim()}>
												Add member
											</button>
											<button class="ctc-btn ctc-btn-secondary" type="button" on:click={() => (showAddMember = false)}>
												Cancel
											</button>
										</div>
									</form>
								{/if}

								<div class="ctc-panel">
									<div class="ctc-table-wrap">
										<table class="ctc-table">
											<thead>
												<tr>
													<th scope="col">Member</th>
													<th scope="col">Email</th>
													<th scope="col">Access</th>
													<th scope="col"><span class="sr-only">Actions</span></th>
												</tr>
											</thead>
											<tbody>
												{#each members as member (member.email)}
													<tr>
														<td>
															<div class="flex items-center gap-2 min-w-0">
																<span class="ctc-avatar ctc-avatar-sm">{initials(member.display_name || member.email)}</span>
																<span class="ctc-truncate" style="max-width: 20rem">{member.display_name || member.email}</span>
															</div>
														</td>
														<td class="ctc-td-muted"><span class="ctc-truncate block" style="max-width: 22rem">{member.email}</span></td>
														<td>
															{#if isOwner() && member.role !== 'owner' && !archived}
																<select
																	class="ctc-field ctc-field-inline"
																	value={member.role}
																	aria-label={`Access for ${member.email}`}
																	on:change={(e) => changeRole(member, e.currentTarget.value)}
																>
																	<option value="editor">Editor</option>
																	<option value="viewer">Viewer</option>
																</select>
															{:else}
																<span class="ctc-badge {member.role === 'owner' ? 'ctc-badge-brass' : ''} capitalize">{member.role}</span>
															{/if}
														</td>
														<td class="ctc-td-num">
															{#if isOwner() && member.role !== 'owner' && !archived}
																<button class="ctc-btn ctc-btn-danger ctc-btn-sm" on:click={() => confirmRemoveMember(member)}>
																	Remove
																</button>
															{/if}
														</td>
													</tr>
												{/each}
											</tbody>
										</table>
									</div>
								</div>
							</div>
						</div>

					<!-- ================= Activity ================= -->
					{:else if tab === 'activity'}
						<div class="ctc-collab-scroll">
							<div class="ctc-collab-content">
								<div class="ctc-section-head">
									<h3 class="ctc-section-title">Project activity</h3>
								</div>
								<div class="ctc-panel" style="padding: 14px 18px 6px">
									{#if activity.length}
										<div class="ctc-timeline">
											{#each activity as event (event.id)}
												<div class="ctc-timeline-item" data-tone={activityTone(event.action)}>
													<div class="ctc-timeline-text">
														<strong>{event.actor_name}</strong>
														{activitySentence(event)}
													</div>
													<div class="ctc-timeline-time" title={exactTime(event.created_at)}>
														{relativeTime(event.created_at)}
													</div>
												</div>
											{/each}
										</div>
									{:else}
										<div class="ctc-empty">
											<div class="ctc-empty-title">No activity yet</div>
											<p class="ctc-empty-text">Project changes, messages and AI requests will appear here.</p>
										</div>
									{/if}
								</div>
							</div>
						</div>

					<!-- ================= Insights (administrators) ================= -->
					{:else if tab === 'insights'}
						<div class="ctc-collab-scroll">
							<div class="ctc-collab-content">
								{#if analytics}
									<div class="ctc-grid-3">
										<div class="ctc-stat">
											<div class="ctc-stat-label">Active projects</div>
											<div class="ctc-stat-value">{analytics.totals?.active_projects ?? 0}</div>
										</div>
										<div class="ctc-stat">
											<div class="ctc-stat-label">Archived projects</div>
											<div class="ctc-stat-value">{analytics.totals?.archived_projects ?? 0}</div>
										</div>
										<div class="ctc-stat">
											<div class="ctc-stat-label">Memberships</div>
											<div class="ctc-stat-value">{analytics.totals?.memberships ?? 0}</div>
										</div>
										<div class="ctc-stat">
											<div class="ctc-stat-label">Shared chats</div>
											<div class="ctc-stat-value">{analytics.totals?.shared_chats ?? 0}</div>
										</div>
										<div class="ctc-stat">
											<div class="ctc-stat-label">Shared messages</div>
											<div class="ctc-stat-value">{analytics.totals?.shared_messages ?? 0}</div>
										</div>
										<div class="ctc-stat">
											<div class="ctc-stat-label">AI requests</div>
											<div class="ctc-stat-value">{analytics.totals?.ai_requests ?? 0}</div>
										</div>
									</div>

									{#if analytics.ai_by_employee?.length}
										<div class="ctc-section-head" style="margin-top: 24px">
											<h3 class="ctc-section-title">AI requests by employee</h3>
										</div>
										<div class="ctc-panel">
											<table class="ctc-table">
												<thead>
													<tr>
														<th scope="col">Employee</th>
														<th scope="col" class="ctc-th-num">AI requests</th>
													</tr>
												</thead>
												<tbody>
													{#each analytics.ai_by_employee as row}
														<tr>
															<td>
																<div class="flex items-center gap-2">
																	<span class="ctc-avatar ctc-avatar-sm">{initials(row.name)}</span>
																	<span>{row.name ?? 'Unknown'}</span>
																</div>
															</td>
															<td class="ctc-td-num" style="font-weight: 600">{row.ai_requests}</td>
														</tr>
													{/each}
												</tbody>
											</table>
										</div>
									{/if}

									{#if analytics.cost_note}
										<div class="ctc-alert ctc-alert-info mt-4">
											<span>{analytics.cost_note}</span>
										</div>
									{/if}
								{:else}
									<div class="ctc-panel">
										<div class="ctc-empty">
											<div class="ctc-empty-title">Insights unavailable</div>
											<p class="ctc-empty-text">
												Collaboration insights need an administrator session. Try again from the
												administrator dashboard if this keeps happening.
											</p>
										</div>
									</div>
								{/if}
							</div>
						</div>
					{/if}
				{/if}
			</section>
		</div>
	{/if}

	<!-- ================= New project dialog ================= -->
	{#if showNewProject}
		<div class="ctc-scrim" role="presentation" on:click|self={() => (showNewProject = false)}>
			<form class="ctc-dialog" role="dialog" aria-modal="true" aria-label="New shared project" on:submit|preventDefault={submitProject}>
				<div class="ctc-dialog-head">
					<h2 class="ctc-dialog-title">New shared project</h2>
					<p class="ctc-dialog-text">You become the owner and can invite colleagues as editors or viewers.</p>
				</div>
				<div class="ctc-dialog-body">
					<label class="ctc-label" for="new-project-name">Project name</label>
					<!-- svelte-ignore a11y-autofocus -->
					<input
						id="new-project-name"
						class="ctc-field"
						bind:value={projectName}
						placeholder="e.g. Marina Tower — Fit-out"
						autofocus
					/>
				</div>
				<div class="ctc-dialog-foot">
					<button class="ctc-btn ctc-btn-secondary" type="button" on:click={() => (showNewProject = false)}>Cancel</button>
					<button class="ctc-btn ctc-btn-primary" type="submit" disabled={!projectName.trim()}>Create project</button>
				</div>
			</form>
		</div>
	{/if}

	<!-- ================= Dialog ================= -->
	{#if dialog}
		<div class="ctc-scrim" role="presentation" on:click|self={() => (dialog = null)}>
			<div class="ctc-dialog {dialog.danger ? 'ctc-dialog-danger' : ''}" role="dialog" aria-modal="true" aria-label={dialog.title}>
				<div class="ctc-dialog-head">
					<h2 class="ctc-dialog-title">{dialog.title}</h2>
					{#if dialog.message}
						<p class="ctc-dialog-text">{dialog.message}</p>
					{/if}
				</div>

				{#if dialog.kind === 'input'}
					<div class="ctc-dialog-body">
						<label class="ctc-label" for="dialog-input">{dialog.label}</label>
						<!-- svelte-ignore a11y-autofocus -->
						<input id="dialog-input" class="ctc-field" bind:value={dialog.value} autofocus />
					</div>
				{:else if dialog.kind === 'select'}
					<div class="ctc-dialog-body">
						<label class="ctc-label" for="dialog-select">{dialog.label}</label>
						<select id="dialog-select" class="ctc-field" bind:value={dialog.value}>
							{#each dialog.options as option}
								<option value={option.value}>{option.label}</option>
							{/each}
						</select>
					</div>
				{/if}

				<div class="ctc-dialog-foot">
					<button class="ctc-btn ctc-btn-secondary" on:click={() => (dialog = null)}>Cancel</button>
					<button
						class="ctc-btn {dialog.danger ? 'ctc-btn-danger-solid' : 'ctc-btn-primary'}"
						disabled={dialog.kind !== 'confirm' && !dialog.value}
						on:click={() => runDialog()}
					>
						{dialog.confirmLabel}
					</button>
				</div>
			</div>
		</div>
	{/if}
</div>
