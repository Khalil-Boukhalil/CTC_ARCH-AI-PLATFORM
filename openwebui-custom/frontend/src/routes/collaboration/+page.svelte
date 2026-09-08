<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';
	import Markdown from '$lib/components/chat/Messages/Markdown.svelte';
	import {
		addMember, addReaction, archiveProject, cancelAiJob, collaborationSocket, createChat, createProject,
		deleteProjectFile, downloadProjectFile, getActivity, getProject, getReactions, getUnread, listFiles,
		listNotifications, listProjects, markChatRead, projectSocket, readNotification, removeMember,
		renameProject, retryAiJob, sendMessage, syncChat, transferOwnership, updateMember, uploadProjectFile
	} from '$lib/apis/collaboration';

	let projects: any[] = [];
	let project: any = null;
	let selectedChat: any = null;
	let messages: any[] = [];
	let presence: any[] = [];
	let projectPresence: any[] = [];
	let typing: any[] = [];
	let activity: any[] = [];
	let activityOpen = false;
	let notifications: any[] = [];
	let unread: any = { chats: {}, projects: {}, notifications: 0 };
	let files: any[] = [];
	let reactions: Record<string, any[]> = {};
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

	const token = () => localStorage.token ?? '';
	const canWrite = () => ['owner', 'editor'].includes(project?.current_user_role);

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
			if (selectedChat?.id === chatId) reconnect = setTimeout(() => connectSocket(chatId), 1500);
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

	async function upload(event: Event) {
		const input = event.currentTarget as HTMLInputElement; const file = input.files?.[0]; if (!file || !project) return;
		try { await uploadProjectFile(token(), project.id, file); files = await listFiles(token(), project.id); }
		catch (error) { toast.error(`${error}`); } finally { input.value = ''; }
	}

	async function removeFile(item: any) {
		if (!confirm(`Remove ${item.original_name}?`)) return;
		try { await deleteProjectFile(token(), item.id); files = files.filter((file) => file.id !== item.id); }
		catch (error) { toast.error(`${error}`); }
	}

	async function editProject() {
		const name = window.prompt('Project name', project.name); if (!name) return;
		try { await renameProject(token(), project.id, name, project.version); await selectProject(project); }
		catch (error) { toast.error(`${error}`); }
	}

	async function toggleArchive() {
		try { await archiveProject(token(), project.id, project.version, Boolean(project.archived_at)); await loadProjects(); await selectProject(project); }
		catch (error) { toast.error(`${error}`); }
	}

	async function transfer() {
		const email = window.prompt('New owner email'); if (!email) return;
		try { await transferOwnership(token(), project.id, email, project.version); await selectProject(project); }
		catch (error) { toast.error(`${error}`); }
	}

	async function openNotification(item: any) {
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
	}

	function closeProjectSocket() {
		if (projectReconnect) clearTimeout(projectReconnect); projectReconnect = null;
		if (projectHeartbeat) clearInterval(projectHeartbeat); projectHeartbeat = null;
		if (projectUpdates) { projectUpdates.onclose = null; projectUpdates.close(); }
		projectUpdates = null;
	}

	async function submitProject() {
		if (!projectName.trim()) return;
		try { const created = await createProject(token(), projectName); projectName = ''; await loadProjects(); await selectProject(created); }
		catch (error) { toast.error(`${error}`); }
	}

	async function submitChat() {
		if (!chatTitle.trim() || !project) return;
		try { const chat = await createChat(token(), project.id, chatTitle); chatTitle = ''; await selectProject(project); await selectChat(chat); }
		catch (error) { toast.error(`${error}`); }
	}

	async function submitMember() {
		if (!memberEmail.trim() || !project) return;
		try { await addMember(token(), project.id, { email: memberEmail, role: memberRole }); memberEmail = ''; await selectProject(project); }
		catch (error) { toast.error(`${error}`); }
	}

	async function changeRole(member: any, role: string) {
		try { await updateMember(token(), project.id, member.email, role, member.version); await selectProject(project); }
		catch (error) { toast.error(`${error}`); }
	}

	async function deleteMember(member: any) {
		if (!confirm(`Remove ${member.email} from this project?`)) return;
		try { await removeMember(token(), project.id, member.email); await selectProject(project); }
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

	async function controlAi(message: any) {
		if (!message.ai_job_id) return;
		try {
			if (['pending', 'streaming'].includes(message.status)) await cancelAiJob(token(), message.ai_job_id);
			else await retryAiJob(token(), message.ai_job_id);
			await recoverChat(selectedChat.id);
		} catch (error) { toast.error(`${error}`); }
	}

	onMount(() => {
		loadProjects().catch((error) => toast.error(`${error}`)).finally(() => loading = false);
		return () => { closeSocket(); closeProjectSocket(); };
	});
</script>

<svelte:head><title>Shared Projects · CTC-ARCH AI</title></svelte:head>

<div class="h-full min-h-0 flex flex-col bg-white dark:bg-gray-900 text-gray-800 dark:text-gray-100">
	<header class="px-4 sm:px-6 py-4 border-b border-gray-100 dark:border-gray-800 flex items-start justify-between gap-4">
		<div><h1 class="text-xl font-semibold">Shared Projects</h1><p class="text-sm text-gray-500 dark:text-gray-400">Work together in real time while keeping your own CTC-ARCH account.</p></div>
		<details class="relative"><summary class="cursor-pointer text-sm list-none">Notifications{#if unread.notifications}<span class="ml-1 rounded-full bg-red-600 text-white px-1.5 text-xs">{unread.notifications}</span>{/if}</summary><div class="absolute right-0 z-20 mt-2 w-72 max-h-80 overflow-y-auto rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900 shadow-lg p-2">{#if notifications.length}{#each notifications as item}<button class="w-full text-left rounded-lg p-2 text-xs hover:bg-gray-100 dark:hover:bg-gray-800 {item.read_at ? 'opacity-60' : 'font-medium'}" on:click={() => openNotification(item)}><div>{item.title}</div><div class="text-gray-500">{new Date(item.created_at).toLocaleString()}</div></button>{/each}{:else}<div class="p-2 text-xs text-gray-500">No notifications</div>{/if}</div></details>
	</header>

	{#if loading}
		<div class="m-auto text-sm text-gray-500">Loading shared projects…</div>
	{:else}
		<div class="flex-1 min-h-0 grid grid-cols-1 md:grid-cols-[14rem_16rem_minmax(0,1fr)]">
			<aside class="border-b md:border-b-0 md:border-r border-gray-100 dark:border-gray-800 p-3 overflow-y-auto">
				<form class="flex gap-2 mb-3" on:submit|preventDefault={submitProject}>
					<input class="min-w-0 flex-1 rounded-lg border border-gray-200 dark:border-gray-700 bg-transparent px-3 py-2 text-sm" bind:value={projectName} placeholder="New project" aria-label="New project name" />
					<button class="rounded-lg bg-black dark:bg-white text-white dark:text-black px-3" title="Create project">+</button>
				</form>
				{#each projects as item}
					<button class="w-full text-left rounded-lg px-3 py-2 mb-1 text-sm {project?.id === item.id ? 'bg-gray-100 dark:bg-gray-800' : 'hover:bg-gray-50 dark:hover:bg-gray-850'}" on:click={() => selectProject(item)}>
						<div class="flex justify-between gap-2"><span class="font-medium truncate">{item.name}</span>{#if unread.projects[item.id]}<span class="rounded-full bg-blue-600 text-white px-1.5 text-xs">{unread.projects[item.id]}</span>{/if}</div><div class="text-xs text-gray-500 capitalize">{item.current_user_role}{item.archived_at ? ' · archived' : ''}</div>
					</button>
				{/each}
			</aside>

			<aside class="border-b md:border-b-0 md:border-r border-gray-100 dark:border-gray-800 p-3 overflow-y-auto">
				{#if project}
					<div class="flex items-center justify-between gap-2 px-1 mb-2">
						<h2 class="font-semibold truncate">{project.name}</h2>
						<div class="flex -space-x-1" aria-label={`${projectPresence.length} project viewers`}>{#each projectPresence as person}<span class="size-6 rounded-full bg-blue-600 text-white text-[10px] grid place-items-center ring-2 ring-white dark:ring-gray-900" title={`${person.name} is viewing this project`}>{person.name.slice(0, 1).toUpperCase()}</span>{/each}</div>
					</div>
					{#if project.current_user_role === 'owner'}<div class="flex flex-wrap gap-2 px-1 mb-3 text-xs"><button on:click={editProject}>Rename</button><button on:click={toggleArchive}>{project.archived_at ? 'Restore' : 'Archive'}</button><button on:click={transfer}>Transfer owner</button></div>{/if}
					{#if canWrite()}
						<form class="flex gap-2 mb-3" on:submit|preventDefault={submitChat}>
							<input class="min-w-0 flex-1 rounded-lg border border-gray-200 dark:border-gray-700 bg-transparent px-3 py-2 text-sm" bind:value={chatTitle} placeholder="New shared chat" aria-label="New shared chat title" />
							<button class="rounded-lg border border-gray-200 dark:border-gray-700 px-3" title="Create chat">+</button>
						</form>
					{/if}
					{#each project.chats as chat}
						<button class="w-full text-left rounded-lg px-3 py-2 mb-1 text-sm flex justify-between gap-2 {selectedChat?.id === chat.id ? 'bg-gray-100 dark:bg-gray-800' : 'hover:bg-gray-50 dark:hover:bg-gray-850'}" on:click={() => selectChat(chat)}><span class="truncate">{chat.title}</span>{#if unread.chats[chat.id]}<span class="rounded-full bg-blue-600 text-white px-1.5 text-xs">{unread.chats[chat.id]}</span>{/if}</button>
					{/each}
					<details class="mt-5 border-t border-gray-100 dark:border-gray-800 pt-3" open={project.current_user_role === 'owner'}>
						<summary class="text-xs font-semibold uppercase tracking-wide text-gray-500 cursor-pointer">Members ({project.members.length})</summary>
						<div class="mt-2 space-y-2">
							{#each project.members as member}
								<div class="text-xs rounded-lg bg-gray-50 dark:bg-gray-850 p-2">
									<div class="truncate font-medium">{member.display_name || member.email}</div><div class="truncate text-gray-500">{member.email}</div>
									{#if project.current_user_role === 'owner' && member.role !== 'owner'}
										<div class="flex gap-1 mt-1"><select class="bg-transparent border rounded px-1" value={member.role} on:change={(e) => changeRole(member, e.currentTarget.value)}><option value="editor">editor</option><option value="viewer">viewer</option></select><button class="text-red-600" on:click={() => deleteMember(member)}>Remove</button></div>
									{:else}<div class="capitalize text-gray-500">{member.role}</div>{/if}
								</div>
							{/each}
						</div>
						{#if project.current_user_role === 'owner'}
							<form class="mt-3 space-y-2" on:submit|preventDefault={submitMember}><input class="w-full rounded-lg border border-gray-200 dark:border-gray-700 bg-transparent px-2 py-1.5 text-xs" type="email" bind:value={memberEmail} placeholder="employee@ctc-arch.com" aria-label="Member email" /><div class="flex gap-2"><select class="flex-1 rounded-lg border bg-transparent px-2 text-xs" bind:value={memberRole}><option value="editor">Editor</option><option value="viewer">Viewer</option></select><button class="rounded-lg bg-black dark:bg-white text-white dark:text-black px-3 py-1.5 text-xs">Add</button></div></form>
						{/if}
					</details>
					<details class="mt-4 border-t border-gray-100 dark:border-gray-800 pt-3"><summary class="text-xs font-semibold uppercase tracking-wide text-gray-500 cursor-pointer">Files ({files.length})</summary><div class="mt-2 space-y-2">{#each files as item}<div class="flex items-center gap-2 text-xs"><button class="truncate text-left flex-1" on:click={() => downloadProjectFile(token(), item).catch((error) => toast.error(`${error}`))}>{item.original_name}</button>{#if canWrite()}<button class="text-red-600" on:click={() => removeFile(item)}>Remove</button>{/if}</div>{/each}{#if canWrite()}<label class="block text-xs cursor-pointer text-blue-600">Upload file<input class="hidden" type="file" on:change={upload} /></label>{/if}</div></details>
					<details class="mt-4 border-t border-gray-100 dark:border-gray-800 pt-3" bind:open={activityOpen} on:toggle={() => activityOpen && getActivity(token(), project.id).then((value) => activity = value).catch(() => undefined)}>
						<summary class="text-xs font-semibold uppercase tracking-wide text-gray-500 cursor-pointer">Activity</summary>
						<div class="mt-2 space-y-2 max-h-72 overflow-y-auto">
							{#each activity as event}<div class="text-xs"><div><span class="font-medium">{event.actor_name}</span> · {event.action.replaceAll('.', ' ')}</div><div class="text-gray-500">{new Date(event.created_at).toLocaleString()}</div></div>{/each}
						</div>
					</details>
				{/if}
			</aside>

			<main class="min-h-[26rem] min-w-0 flex flex-col">
				{#if selectedChat}
					<div class="px-4 py-3 border-b border-gray-100 dark:border-gray-800 flex items-center justify-between gap-3"><div class="font-semibold truncate">{selectedChat.title}</div><div class="flex -space-x-1" aria-label={`${presence.length} people online`}>{#each presence as person}<span class="size-7 rounded-full bg-emerald-600 text-white text-xs grid place-items-center ring-2 ring-white dark:ring-gray-900" title={`${person.name} is online`}>{person.name.slice(0, 1).toUpperCase()}</span>{/each}</div></div>
					<div bind:this={messageList} class="flex-1 min-h-0 overflow-y-auto p-4 sm:p-6 space-y-5">
						{#each messages as message (message.id)}
							<div class={message.role === 'user' ? 'ml-auto max-w-[85%]' : 'mr-auto w-full max-w-3xl'}>
								<div class="text-xs text-gray-500 mb-1">{message.role === 'assistant' ? 'CTC-ARCH AI' : message.sender_name} · #{message.sequence}</div>
								<div class={message.role === 'user' ? 'rounded-2xl bg-gray-100 dark:bg-gray-800 px-4 py-3 whitespace-pre-wrap' : 'prose dark:prose-invert max-w-none'}>
									{#if message.role === 'assistant'}<Markdown id={message.id} content={message.content || (message.status === 'pending' ? 'Thinking…' : '')} />{:else}{#each mentionParts(message.content) as part}{#if part.mention}<span class="rounded bg-blue-100 dark:bg-blue-900/50 text-blue-700 dark:text-blue-300 px-0.5 font-medium">{part.text}</span>{:else}{part.text}{/if}{/each}{/if}
								</div>
								<div class="mt-1 flex flex-wrap gap-1">{#each ['❤️', '✅', '👍', '👀'] as emoji}<button class="rounded-full border border-gray-200 dark:border-gray-700 px-1.5 py-0.5 text-xs" on:click={() => toggleReaction(message, emoji)}>{emoji}{(reactions[message.id] ?? []).filter((item) => item.emoji === emoji).length || ''}</button>{/each}</div>
								{#if message.role === 'assistant' && message.ai_job_id && canWrite() && ['pending', 'streaming', 'failed', 'cancelled'].includes(message.status)}
									<button class="mt-1 text-xs text-gray-500 hover:text-gray-900 dark:hover:text-white" on:click={() => controlAi(message)}>{['pending', 'streaming'].includes(message.status) ? 'Cancel generation' : 'Retry generation'}</button>
								{/if}
							</div>
						{/each}
					</div>
					<div class="p-3 sm:p-4 border-t border-gray-100 dark:border-gray-800">
						{#if typing.length}<div class="max-w-3xl mx-auto mb-1 text-xs text-gray-500">{typing.map((person) => person.name).join(', ')} {typing.length === 1 ? 'is' : 'are'} typing…</div>{/if}
						{#if canWrite()}<form class="max-w-3xl mx-auto flex gap-2" on:submit|preventDefault={submitMessage}><textarea class="flex-1 resize-none rounded-2xl border border-gray-200 dark:border-gray-700 bg-transparent px-4 py-3 text-sm" rows="2" bind:value={prompt} on:input={sendTyping} placeholder="Message the shared chat" aria-label="Shared chat message"></textarea><button disabled={sending || !prompt.trim()} class="self-end rounded-full bg-black dark:bg-white text-white dark:text-black px-4 py-2 text-sm disabled:opacity-40">Send</button></form>{:else}<div class="text-center text-sm text-gray-500">Viewers can read this chat but cannot send messages.</div>{/if}
					</div>
				{:else}<div class="m-auto text-center px-6"><div class="text-lg font-medium">Choose a shared chat</div><p class="text-sm text-gray-500 mt-1">Project members see the same messages in the same order.</p></div>{/if}
			</main>
		</div>
	{/if}
</div>
