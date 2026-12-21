// Signing up: a new account together with an organisation of its own, which the new user administers and to which
// they can then add colleagues. Nobody joins someone else's organisation here.
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { googleSignIn, useProviders, useSignUp } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { AuthCard, Divider } from "./AuthCard";

const MIN_PASSWORD = 10; // as services/auth/passwords.py

export function SignupPage() {
  const navigate = useNavigate();
  const signUp = useSignUp();
  const { data: providers } = useProviders();
  const [form, setForm] = useState({ name: "", organisation: "", email: "", password: "", repeat: "" });
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [key]: e.target.value });
  const mismatch = form.repeat.length > 0 && form.repeat !== form.password;

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (mismatch) return;
    signUp.mutate(
      { email: form.email, password: form.password, name: form.name, organisation: form.organisation },
      { onSuccess: () => navigate({ to: "/documents" }) },
    );
  };

  if (providers && !providers.signup) {
    return (
      <AuthCard title="Không tự đăng ký được" subtitle="Máy chủ này chỉ cho người được quản trị viên thêm vào.">
        <Link to="/login" className="text-sm text-ink underline underline-offset-4">
          Về trang đăng nhập
        </Link>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Tạo tài khoản" subtitle="Bạn sẽ là quản trị viên của tổ chức mới, rồi mời đồng nghiệp vào sau.">
      <form className="flex flex-col gap-4" onSubmit={submit}>
        <div className="flex flex-col gap-2">
          <Label htmlFor="organisation">Tên tổ chức</Label>
          <Input id="organisation" required placeholder="Công ty CP …" value={form.organisation} onChange={set("organisation")} />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="name">Họ tên</Label>
          <Input id="name" autoComplete="name" value={form.name} onChange={set("name")} />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="email">Email</Label>
          <Input id="email" type="email" autoComplete="username" required value={form.email} onChange={set("email")} />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="password">Mật khẩu</Label>
          <Input
            id="password"
            type="password"
            autoComplete="new-password"
            required
            minLength={MIN_PASSWORD}
            placeholder={`Ít nhất ${MIN_PASSWORD} ký tự`}
            value={form.password}
            onChange={set("password")}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="repeat">Nhập lại mật khẩu</Label>
          <Input
            id="repeat"
            type="password"
            autoComplete="new-password"
            required
            aria-invalid={mismatch}
            value={form.repeat}
            onChange={set("repeat")}
          />
          {mismatch && <p className="text-sm text-destructive">Hai mật khẩu chưa khớp.</p>}
        </div>
        {signUp.error && (
          <p role="alert" className="text-sm text-destructive">
            {signUp.error.message}
          </p>
        )}
        <Button type="submit" size="lg" disabled={signUp.isPending || mismatch}>
          {signUp.isPending ? "Đang tạo…" : "Tạo tài khoản và tổ chức"}
        </Button>
      </form>
      {providers?.google && (
        <>
          <Divider />
          <Button
            variant="outline"
            size="lg"
            disabled={!form.organisation.trim()}
            title={form.organisation.trim() ? undefined : "Nhập tên tổ chức trước"}
            onClick={() => googleSignIn(form.organisation.trim())}
          >
            Đăng ký bằng Google
          </Button>
        </>
      )}
      <p className="text-sm text-muted-foreground">
        Đã có tài khoản?{" "}
        <Link to="/login" className="text-ink underline underline-offset-4">
          Đăng nhập
        </Link>
      </p>
    </AuthCard>
  );
}
