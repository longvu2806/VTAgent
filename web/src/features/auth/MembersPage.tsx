// The organisation's members, for administrators: add someone by email (with a password, or for Google sign-in),
// remove someone.
import { Trash2Icon, UserPlusIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useAddMember, useMe, useMembers, useRemoveMember, useRenameOrganisation } from "@/api/client";
import type { Role } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ScrollArea } from "@/components/ui/scroll-area";
import { ROLE } from "@/lib/labels";

export function MembersPage() {
  const { data: me } = useMe();
  const { data: members = [], isError } = useMembers();
  const remove = useRemoveMember();

  if (me?.role !== "admin" || isError) {
    return <p className="p-8 text-muted-foreground">Chỉ quản trị viên của tổ chức xem được trang này.</p>;
  }
  const tenant = me.tenants.find((t) => t.id === me.tenant_id);
  return (
    <ScrollArea className="h-full">
      <div className="mx-auto flex max-w-4xl flex-col gap-6 px-8 py-8">
        <header className="flex flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight text-ink">Thành viên</h1>
          <p className="text-muted-foreground">
            Những người dùng được tài liệu của {tenant?.name ?? me.tenant_id}. Không ai tự đăng ký được.
          </p>
        </header>
        <RenameOrganisation current={tenant?.name ?? ""} />
        <AddMember />
        <table className="w-full text-sm">
          <thead className="border-b text-left text-xs text-muted-foreground">
            <tr>
              <th className="py-2 pr-4 font-medium">Email</th>
              <th className="py-2 pr-4 font-medium">Vai trò</th>
              <th className="py-2 pr-4 font-medium">Đăng nhập bằng</th>
              <th className="w-10" aria-label="Thao tác" />
            </tr>
          </thead>
          <tbody>
            {members.map((m) => (
              <tr key={m.email} className="border-b last:border-0">
                <td className="py-3 pr-4">
                  <div className="font-medium">{m.email}</div>
                  {m.name && <div className="text-xs text-muted-foreground">{m.name}</div>}
                </td>
                <td className="py-3 pr-4">
                  <Badge variant={m.role === "admin" ? "default" : "secondary"}>{ROLE[m.role]}</Badge>
                </td>
                <td className="py-3 pr-4 text-muted-foreground">
                  {[m.password && "Mật khẩu", m.google ? "Google" : !m.password && "Google (chưa đăng nhập lần nào)"]
                    .filter(Boolean)
                    .join(", ")}
                </td>
                <td className="py-3">
                  {m.email !== me.email && (
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      aria-label={`Bỏ ${m.email} khỏi tổ chức`}
                      onClick={() =>
                        remove.mutate(m.email, {
                          onSuccess: () => toast.success(`Đã bỏ ${m.email}`),
                          onError: (e) => toast.error(e.message),
                        })
                      }
                    >
                      <Trash2Icon />
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </ScrollArea>
  );
}

function RenameOrganisation({ current }: { current: string }) {
  const rename = useRenameOrganisation();
  const [name, setName] = useState(current);
  return (
    <form
      className="flex items-end gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        rename.mutate(name, { onSuccess: () => toast.success("Đã đổi tên tổ chức"), onError: (err) => toast.error(err.message) });
      }}
    >
      <div className="flex flex-1 flex-col gap-2">
        <Label htmlFor="org-name">Tên tổ chức</Label>
        <Input id="org-name" required value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <Button type="submit" variant="outline" disabled={rename.isPending || !name.trim() || name.trim() === current}>
        Đổi tên
      </Button>
    </form>
  );
}

function AddMember() {
  const add = useAddMember();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState<Role>("member");
  const [password, setPassword] = useState("");

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    add.mutate(
      { email, name, role, password: password || null },
      {
        onSuccess: () => {
          toast.success(`Đã thêm ${email}`);
          setEmail("");
          setName("");
          setPassword("");
        },
        onError: (err) => toast.error(err.message),
      },
    );
  };

  return (
    <form onSubmit={submit} className="grid gap-3 rounded-lg border bg-card p-4 sm:grid-cols-2">
      <div className="flex flex-col gap-2">
        <Label htmlFor="m-email">Email</Label>
        <Input id="m-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="m-name">Tên</Label>
        <Input id="m-name" value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="m-password">Mật khẩu ban đầu</Label>
        <Input
          id="m-password"
          type="password"
          autoComplete="new-password"
          placeholder="Để trống: chỉ đăng nhập bằng Google"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="m-role">Vai trò</Label>
        <select
          id="m-role"
          value={role}
          onChange={(e) => setRole(e.target.value as Role)}
          className="h-8 rounded-lg border border-input bg-transparent px-2 text-sm"
        >
          <option value="member">{ROLE.member}</option>
          <option value="admin">{ROLE.admin}</option>
        </select>
      </div>
      <div className="sm:col-span-2">
        <Button type="submit" disabled={add.isPending}>
          <UserPlusIcon /> Thêm thành viên
        </Button>
      </div>
    </form>
  );
}
