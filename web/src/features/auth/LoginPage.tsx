// Signing in: an email and password, or Google when the server has it set up.
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { ApiError, googleSignIn, useProviders, useSignIn } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { AuthCard, Divider } from "./AuthCard";

export function LoginPage() {
  const navigate = useNavigate();
  const signIn = useSignIn();
  const { data: providers } = useProviders();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    signIn.mutate({ email, password }, { onSuccess: () => navigate({ to: "/" }) });
  };
  const error = signIn.error instanceof ApiError && signIn.error.status === 401 ? "Sai email hoặc mật khẩu." : signIn.error?.message;

  return (
    <AuthCard title="Đăng nhập" subtitle="Hỏi đáp trên tài liệu của tổ chức bạn.">
      <form className="flex flex-col gap-4" onSubmit={submit}>
        <div className="flex flex-col gap-2">
          <Label htmlFor="email">Email</Label>
          <Input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="password">Mật khẩu</Label>
          <Input
            id="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <Button type="submit" size="lg" disabled={signIn.isPending}>
          {signIn.isPending ? "Đang đăng nhập…" : "Đăng nhập"}
        </Button>
      </form>
      {providers?.google && (
        <>
          <Divider />
          <Button variant="outline" size="lg" onClick={() => googleSignIn()}>
            Đăng nhập bằng Google
          </Button>
        </>
      )}
      <p className="text-sm text-muted-foreground">
        {providers?.signup ? (
          <>
            Chưa có tài khoản?{" "}
            <Link to="/signup" className="text-ink underline underline-offset-4">
              Tạo tài khoản và tổ chức mới
            </Link>
          </>
        ) : (
          "Chưa có tài khoản? Nhờ quản trị viên của tổ chức thêm email của bạn."
        )}
      </p>
    </AuthCard>
  );
}
