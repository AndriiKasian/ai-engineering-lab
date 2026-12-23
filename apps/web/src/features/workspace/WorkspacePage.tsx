import { useMutation, useQueryClient } from "@tanstack/react-query";
import { LoaderCircle, MessagesSquare, Plus, PanelLeft } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router";

import { useAuthorizedClient } from "@/features/auth";
import type { ApiClient } from "@/shared/api";
import { Button } from "@/shared/ui/button";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/shared/ui/sheet";

import { SelectedConversationProvider } from "./ConversationActions";
import { ConversationList } from "./ConversationList";
import { ConversationPane } from "./ConversationPane";
import { ModelPicker } from "./ModelPicker";
import type { Choice } from "./selection";
import {
  ApiRequestError,
  createConversation,
  invalidateConversations,
  isConversationId,
} from "./queries";

/**
 * The Workspace (UI Design Specification §5; LLM-only conversations): a
 * conversations panel and the chat, using the full width and height of the
 * application's content area, each scrolling on its own. The selected
 * conversation is in the address (`/workspace/:conversationId`). Below the large
 * breakpoint the panel is a drawer. Message submission and streaming are
 * Task 3.9.3.
 */
export function WorkspacePage() {
  const client = useAuthorizedClient();
  return (
    // The shell's content padding is cancelled so that the Workspace reaches the
    // edges of the content area; the height is the viewport minus the header.
    <div className="-mx-4 -my-6 flex h-[calc(100dvh-3.5rem)] min-h-0 lg:-mx-8">
      {client === null ? (
        <div className="flex flex-1 flex-col p-6">
          <h1 className="text-base font-semibold">Workspace</h1>
          <p
            role="status"
            className="mt-4 flex items-center gap-2 text-sm text-muted-foreground"
          >
            <LoaderCircle
              aria-hidden="true"
              className="size-4 animate-spin text-primary"
            />
            Preparing your session…
          </p>
        </div>
      ) : (
        <Layout client={client} />
      )}
    </div>
  );
}

function Layout({ client }: { client: ApiClient }) {
  const { conversationId } = useParams();
  const [drawer, setDrawer] = useState(false);
  const [choice, setChoice] = useState<Choice | null>(null);
  return (
    <SelectedConversationProvider selected={conversationId ?? null}>
      <aside
        aria-label="Conversations"
        className="hidden w-72 shrink-0 border-r border-border bg-sidebar lg:flex lg:flex-col"
      >
        <Panel client={client} />
      </aside>
      <section
        aria-label="Conversation"
        className="flex min-w-0 flex-1 flex-col"
      >
        {/* A div, not a header element: the application has one banner. */}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-4 py-2.5 lg:px-6">
          <div className="lg:hidden">
            <Sheet open={drawer} onOpenChange={setDrawer}>
              <SheetTrigger asChild>
                <Button variant="outline" size="sm">
                  <PanelLeft aria-hidden="true" />
                  Conversations
                </Button>
              </SheetTrigger>
              <SheetContent
                side="left"
                aria-describedby={undefined}
                className="w-80 gap-0 border-border bg-sidebar text-foreground"
              >
                <SheetHeader className="border-b border-border">
                  <SheetTitle>Conversations</SheetTitle>
                </SheetHeader>
                <Panel
                  client={client}
                  onNavigate={() => {
                    setDrawer(false);
                  }}
                />
              </SheetContent>
            </Sheet>
          </div>
          <h1 className="min-w-0 flex-1 text-base font-semibold tracking-tight">
            Workspace
          </h1>
          <ModelPicker client={client} choice={choice} onChoose={setChoice} />
        </div>
        {conversationId === undefined ? (
          <Centered>
            <NoSelection />
          </Centered>
        ) : !isConversationId(conversationId) ? (
          <Centered>
            <NotFound />
          </Centered>
        ) : (
          <ConversationPane
            key={conversationId}
            client={client}
            conversationId={conversationId}
            choice={choice}
          />
        )}
      </section>
    </SelectedConversationProvider>
  );
}

function Centered({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-0 flex-1 items-center justify-center overflow-y-auto p-6">
      {children}
    </div>
  );
}

/** The conversations panel: a heading and the creation button stay put, the
 * list scrolls. */
function Panel({
  client,
  onNavigate,
}: {
  client: ApiClient;
  onNavigate?: () => void;
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="space-y-3 p-3 pb-2">
        <h2 className="px-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">
          Conversations
        </h2>
        <NewConversation
          client={client}
          {...(onNavigate ? { onNavigate } : {})}
        />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3">
        <ConversationList
          client={client}
          {...(onNavigate ? { onNavigate } : {})}
        />
      </div>
    </div>
  );
}

function NewConversation({
  client,
  onNavigate,
}: {
  client: ApiClient;
  onNavigate?: () => void;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const create = useMutation({
    mutationFn: () => createConversation(client),
    onSuccess: async (conversation) => {
      await invalidateConversations(queryClient);
      onNavigate?.();
      await navigate(`/workspace/${conversation.id}`);
    },
  });
  const limited =
    create.error instanceof ApiRequestError && create.error.status === 429;
  return (
    <div>
      <Button
        className="w-full"
        disabled={create.isPending}
        onClick={() => {
          create.mutate();
        }}
      >
        <Plus aria-hidden="true" />
        {create.isPending ? "Creating…" : "New conversation"}
      </Button>
      {create.isError ? (
        <p role="alert" className="mt-2 text-xs text-destructive">
          {limited
            ? `Too many conversations were created recently${
                create.error instanceof ApiRequestError &&
                create.error.retryAfter !== null
                  ? `; try again in ${String(create.error.retryAfter)} seconds`
                  : ""
              }.`
            : "The conversation could not be created. Try again."}
        </p>
      ) : null}
    </div>
  );
}

function NotFound() {
  return (
    <div
      role="alert"
      className="rounded-xl border border-destructive/50 p-4 text-sm"
    >
      <p className="font-medium">Conversation not found</p>
      <p className="mt-1 text-muted-foreground">
        That address does not name a conversation. Choose one from the list.
      </p>
    </div>
  );
}

function NoSelection() {
  return (
    <div className="flex flex-col items-center rounded-xl border border-border bg-surface px-6 py-12 text-center">
      <MessagesSquare aria-hidden="true" className="size-8 text-primary" />
      <p className="mt-4 font-medium">Select or create a conversation</p>
      <p className="mt-1 text-sm text-muted-foreground">
        Your conversations are listed on the left. Each keeps its own stored
        history.
      </p>
    </div>
  );
}
