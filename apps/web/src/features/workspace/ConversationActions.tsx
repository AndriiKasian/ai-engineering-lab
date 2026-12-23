import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Ellipsis, Pencil, Trash2 } from "lucide-react";
import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
  type SyntheticEvent,
} from "react";
import { useNavigate } from "react-router";

import type { ApiClient } from "@/shared/api";
import { Button } from "@/shared/ui/button";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogTitle,
} from "@/shared/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/shared/ui/dropdown-menu";

import {
  ApiRequestError,
  conversationTitle,
  deleteConversation,
  invalidateConversations,
  MAX_TITLE_LENGTH,
  renameConversation,
  workspaceKeys,
} from "./queries";
import { focusRing } from "./styles";

// The conversation open in the Workspace right now, as the Workspace that
// renders the menus sees it. A deletion that completes late reads it at that
// moment, never the address it was started from: it cannot redirect another
// conversation, another page or a later session. It is null once that Workspace
// is gone.
const SelectedConversation = createContext<RefObject<string | null> | null>(
  null,
);

export function SelectedConversationProvider({
  selected,
  children,
}: {
  selected: string | null;
  children: ReactNode;
}) {
  const current = useRef<string | null>(null);
  useEffect(() => {
    current.current = selected;
    return () => {
      current.current = null;
    };
  }, [selected]);
  return (
    <SelectedConversation.Provider value={current}>
      {children}
    </SelectedConversation.Provider>
  );
}

type Dialogs = "rename" | "delete" | null;

/**
 * The ellipsis menu of one conversation (Rename, Delete) with its rename dialog
 * and deletion confirmation. The server is the authority: a run in progress
 * (`409`) or a rejected title (`422`) is shown, not predicted.
 */
export function ConversationActions({
  client,
  conversationId,
  title,
}: {
  client: ApiClient;
  conversationId: string;
  title: string | null;
}) {
  const [open, setOpen] = useState<Dialogs>(null);
  const label = conversationTitle(title);
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={`Actions for ${label}`}
            className={`text-muted-foreground ${focusRing}`}
          >
            <Ellipsis aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem
            onSelect={() => {
              setOpen("rename");
            }}
          >
            <Pencil aria-hidden="true" />
            Rename
          </DropdownMenuItem>
          <DropdownMenuItem
            variant="destructive"
            onSelect={() => {
              setOpen("delete");
            }}
          >
            <Trash2 aria-hidden="true" />
            Delete
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {open === "rename" ? (
        <RenameDialog
          client={client}
          conversationId={conversationId}
          title={title}
          onClose={() => {
            setOpen(null);
          }}
        />
      ) : null}
      {open === "delete" ? (
        <DeleteDialog
          client={client}
          conversationId={conversationId}
          label={label}
          onClose={() => {
            setOpen(null);
          }}
        />
      ) : null}
    </>
  );
}

/** The title as the API will see it: trimmed, 1 to 100 characters. */
function validTitle(value: string): string | null {
  const trimmed = value.trim();
  return trimmed.length >= 1 && Array.from(trimmed).length <= MAX_TITLE_LENGTH
    ? trimmed
    : null;
}

function RenameDialog({
  client,
  conversationId,
  title,
  onClose,
}: {
  client: ApiClient;
  conversationId: string;
  title: string | null;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [value, setValue] = useState(title ?? "");
  const [invalid, setInvalid] = useState(false);
  const rename = useMutation({
    mutationFn: (next: string) =>
      renameConversation(client, conversationId, next),
    onSuccess: async () => {
      onClose();
      await Promise.all([
        invalidateConversations(queryClient),
        queryClient.invalidateQueries({
          queryKey: workspaceKeys.conversation(conversationId),
        }),
      ]);
    },
  });
  const status =
    rename.error instanceof ApiRequestError ? rename.error.status : 0;

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    const next = validTitle(value);
    setInvalid(next === null);
    if (next !== null && !rename.isPending) rename.mutate(next);
  }

  const problem = invalid
    ? `Enter a title of 1 to ${String(MAX_TITLE_LENGTH)} characters.`
    : status === 422
      ? "That title is not accepted. Use plain text of 1 to 100 characters."
      : status === 404
        ? "This conversation no longer exists."
        : rename.isError
          ? "The title could not be saved. Try again."
          : null;

  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !rename.isPending) onClose();
      }}
    >
      <DialogContent aria-describedby="rename-description">
        <DialogTitle>Rename conversation</DialogTitle>
        <DialogDescription id="rename-description">
          Choose a title of up to {MAX_TITLE_LENGTH} characters.
        </DialogDescription>
        <form onSubmit={submit} noValidate className="grid gap-4">
          <div className="grid gap-1.5">
            <label htmlFor="conversation-title" className="text-sm font-medium">
              Title
            </label>
            <input
              id="conversation-title"
              value={value}
              onChange={(event) => {
                setValue(event.target.value);
                setInvalid(false);
              }}
              autoComplete="off"
              placeholder="Conversation"
              aria-invalid={problem !== null}
              aria-describedby={problem !== null ? "rename-problem" : undefined}
              className={`h-9 w-full rounded-md border border-input bg-background px-3 text-sm placeholder:text-muted-foreground ${focusRing}`}
            />
            {problem !== null ? (
              <p
                id="rename-problem"
                role="alert"
                className="text-xs text-destructive"
              >
                {problem}
              </p>
            ) : null}
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={rename.isPending}
              onClick={onClose}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={rename.isPending}>
              {rename.isPending ? "Saving…" : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function DeleteDialog({
  client,
  conversationId,
  label,
  onClose,
}: {
  client: ApiClient;
  conversationId: string;
  label: string;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const selected = useContext(SelectedConversation);
  const remove = useMutation({
    mutationFn: () => deleteConversation(client, conversationId),
    onSuccess: async () => {
      onClose();
      // Leave the deleted conversation first, then drop what is cached of it
      // (its pages and any request still running), then refresh the list.
      if (selected?.current === conversationId) {
        await navigate("/workspace", { replace: true });
      }
      const key = workspaceKeys.conversation(conversationId);
      await queryClient.cancelQueries({ queryKey: key });
      queryClient.removeQueries({ queryKey: key });
      await invalidateConversations(queryClient);
    },
  });
  const status =
    remove.error instanceof ApiRequestError ? remove.error.status : 0;

  return (
    <AlertDialog
      open
      onOpenChange={(next) => {
        if (!next && !remove.isPending) onClose();
      }}
    >
      <AlertDialogContent>
        <AlertDialogTitle>Delete this conversation?</AlertDialogTitle>
        <AlertDialogDescription>
          “{label}” is removed from your workspace and cannot be restored here.
          Deleting does not erase the records the service retains, such as
          stored messages and usage records.
        </AlertDialogDescription>
        {remove.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {status === 409
              ? "A response is still being generated in this conversation. Wait for it to finish, then try again."
              : "The conversation could not be deleted. Try again."}
          </p>
        ) : null}
        <DialogFooter>
          <AlertDialogCancel asChild>
            <Button variant="outline" disabled={remove.isPending}>
              Cancel
            </Button>
          </AlertDialogCancel>
          <Button
            variant="destructive"
            disabled={remove.isPending}
            onClick={() => {
              remove.mutate();
            }}
          >
            {remove.isPending ? "Deleting…" : "Delete"}
          </Button>
        </DialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
