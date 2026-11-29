/** Fenêtres des espaces : création, réglages et membres. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Dialog, Field, FormError, Input, Select } from "@trameo/ui";
import { LogOut, UserMinus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api } from "./api.ts";
import { navigate } from "./navigation.ts";
import { errorMessage, useUser } from "./session.tsx";
import {
  type Role,
  roleLabel,
  useRefreshWorkspaces,
  useWorkspace,
  type WorkspaceInfo,
} from "./workspace.tsx";

const ROLES: Role[] = ["owner", "editor", "commenter", "viewer"];

const roleHint: Record<Role, string> = {
  owner: "modifie tout et gère les membres",
  editor: "crée et modifie les pages",
  commenter: "lit les pages (les commentaires viendront)",
  viewer: "lit les pages",
};

export function CreateWorkspaceDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { select } = useWorkspace();
  const refresh = useRefreshWorkspaces();
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const { data, error } = await api.POST("/api/v1/workspaces", { body: { name } });
    if (error || !data) {
      setError(errorMessage(error));
      return;
    }
    await refresh();
    select(data.id);
    navigate("/");
    setName("");
    onOpenChange(false);
  };
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Nouvel espace partagé"
      description="Un espace a ses propres pages et ses membres. Vous en serez propriétaire."
    >
      <form className="flex flex-col gap-3" onSubmit={submit}>
        <Field label="Nom de l'espace">
          {(props) => (
            <Input
              {...props}
              required
              autoFocus
              maxLength={200}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          )}
        </Field>
        <FormError>{error}</FormError>
        <div>
          <Button type="submit" variant="primary">
            Créer l'espace
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function WorkspaceDialog({
  workspace,
  open,
  onOpenChange,
}: {
  workspace: WorkspaceInfo;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const user = useUser();
  const queryClient = useQueryClient();
  const refresh = useRefreshWorkspaces();
  const owner = workspace.role === "owner";
  const membersKey = ["members", workspace.id];
  const members = useQuery({
    queryKey: membersKey,
    enabled: open && !workspace.personal,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces/{workspace_id}/members", {
        params: { path: { workspace_id: workspace.id } },
      });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
  const [name, setName] = useState(workspace.name);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("editor");
  const [error, setError] = useState<string | null>(null);
  const path = { params: { path: { workspace_id: workspace.id } } };

  const changed = async (result: { error?: unknown }) => {
    setError(result.error ? errorMessage(result.error) : null);
    await queryClient.invalidateQueries({ queryKey: membersKey });
  };

  const rename = async (event: FormEvent) => {
    event.preventDefault();
    const { error } = await api.PATCH("/api/v1/workspaces/{workspace_id}", {
      ...path,
      body: { name },
    });
    setError(error ? errorMessage(error) : null);
    if (!error) await refresh();
  };
  const add = useMutation({
    mutationFn: async () =>
      api.POST("/api/v1/workspaces/{workspace_id}/members", { ...path, body: { email, role } }),
    onSuccess: async (result) => {
      if (!result.error) setEmail("");
      await changed(result);
    },
  });
  const setMemberRole = async (userId: string, next: Role) =>
    changed(
      await api.PATCH("/api/v1/workspaces/{workspace_id}/members/{user_id}", {
        params: { path: { workspace_id: workspace.id, user_id: userId } },
        body: { role: next },
      }),
    );
  const remove = async (userId: string) => {
    const result = await api.DELETE("/api/v1/workspaces/{workspace_id}/members/{user_id}", {
      params: { path: { workspace_id: workspace.id, user_id: userId } },
    });
    if (userId === user.id && !result.error) {
      // On a quitté l'espace : retour à l'espace personnel.
      onOpenChange(false);
      await refresh();
      navigate("/");
      return;
    }
    await changed(result);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={workspace.personal ? "Espace personnel" : "Réglages de l'espace"}
      description={
        workspace.personal
          ? "Votre espace personnel n'est visible que par vous. Pour travailler à plusieurs, créez un espace partagé."
          : `Votre rôle : ${roleLabel[workspace.role]}.`
      }
    >
      <div className="flex flex-col gap-5">
        {owner && (
          <form className="flex items-end gap-2" onSubmit={rename}>
            <div className="flex-1">
              <Field label="Nom de l'espace">
                {(props) => (
                  <Input
                    {...props}
                    required
                    maxLength={200}
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                  />
                )}
              </Field>
            </div>
            <Button type="submit" disabled={name.trim() === workspace.name}>
              Renommer
            </Button>
          </form>
        )}

        {!workspace.personal && (
          <section className="flex flex-col gap-3">
            <h3 className="text-[12px] font-semibold tracking-wide text-fg-faint uppercase">
              Membres
            </h3>
            {owner && (
              <form
                className="flex flex-wrap items-end gap-2"
                onSubmit={(event) => {
                  event.preventDefault();
                  add.mutate();
                }}
              >
                <div className="min-w-48 flex-1">
                  <Field label="Ajouter un compte existant">
                    {(props) => (
                      <Input
                        {...props}
                        type="email"
                        required
                        placeholder="adresse@exemple.fr"
                        value={email}
                        onChange={(event) => setEmail(event.target.value)}
                      />
                    )}
                  </Field>
                </div>
                <Select
                  aria-label="Rôle du nouveau membre"
                  className="w-auto"
                  value={role}
                  onChange={(event) => setRole(event.target.value as Role)}
                >
                  {ROLES.map((r) => (
                    <option key={r} value={r}>
                      {roleLabel[r]}
                    </option>
                  ))}
                </Select>
                <Button type="submit" variant="primary" disabled={add.isPending}>
                  Ajouter
                </Button>
              </form>
            )}
            <FormError>{error}</FormError>
            <ul className="flex flex-col divide-y divide-border">
              {(members.data ?? []).map((member) => {
                const self = member.user_id === user.id;
                return (
                  <li key={member.user_id} className="flex items-center gap-2 py-1.5">
                    <div className="min-w-0 flex-1">
                      <p className="truncate">
                        {member.name}
                        {self && <span className="text-fg-faint"> (vous)</span>}
                      </p>
                      <p className="truncate text-[12px] text-fg-faint">{member.email}</p>
                    </div>
                    {owner ? (
                      <Select
                        aria-label={`Rôle de ${member.name}`}
                        title={roleHint[member.role]}
                        className="w-auto"
                        value={member.role}
                        onChange={(event) =>
                          setMemberRole(member.user_id, event.target.value as Role)
                        }
                      >
                        {ROLES.map((r) => (
                          <option key={r} value={r}>
                            {roleLabel[r]}
                          </option>
                        ))}
                      </Select>
                    ) : (
                      <span className="text-[12px] text-fg-muted">{roleLabel[member.role]}</span>
                    )}
                    {(owner || self) && (
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={self ? "Quitter l'espace" : `Retirer ${member.name}`}
                        title={self ? "Quitter l'espace" : "Retirer de l'espace"}
                        onClick={() => remove(member.user_id)}
                      >
                        {self ? <LogOut className="size-4" /> : <UserMinus className="size-4" />}
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
            <p className="text-[12px] text-fg-faint">
              {ROLES.map((r) => `${roleLabel[r]} : ${roleHint[r]}`).join(" · ")}. Pour inviter
              quelqu'un qui n'a pas de compte, demandez un lien à l'administrateur.
            </p>
          </section>
        )}
      </div>
    </Dialog>
  );
}
