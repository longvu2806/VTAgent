import { Link, useNavigate } from "@tanstack/react-router";
import { BuildingIcon, CheckIcon, LogOutIcon, MoonIcon, SunIcon, UserIcon } from "lucide-react";
import { useTheme } from "next-themes";
import { useMe, useSignOut, useSwitchTenant } from "@/api/client";
import logoDark from "@/assets/logo-dark.png";
import logoLight from "@/assets/logo-light.png";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { forgetAllChats } from "@/features/chat/chats";
import { ROLE } from "@/lib/labels";
import { useUi } from "@/stores/ui";

export function TopBar() {
  const { resolvedTheme, setTheme } = useTheme();
  const dark = resolvedTheme === "dark";
  const { data: me } = useMe();
  const signOut = useSignOut();
  const switchTenant = useSwitchTenant();
  const navigate = useNavigate();
  const tenant = me?.tenants.find((t) => t.id === me.tenant_id);
  const leave = () =>
    signOut.mutate(undefined, {
      onSuccess: () => {
        reset();
        navigate({ to: "/login" });
      },
    });

  // Everything shown belongs to one organisation: leaving it closes what was open.
  const reset = () => {
    forgetAllChats();
    useUi.getState().closeSource();
    navigate({ to: "/" });
  };

  return (
    <header className="flex h-12 shrink-0 items-center gap-3 border-b bg-background px-4">
      <Link to="/" className="flex items-center gap-3 rounded-sm outline-offset-4">
        <img src={logoLight} alt="VTAgent" className="h-7 w-auto dark:hidden" />
        <img src={logoDark} alt="VTAgent" className="hidden h-7 w-auto dark:block" />
        {tenant && <span className="hidden border-l pl-3 text-sm text-muted-foreground sm:inline">{tenant.name}</span>}
      </Link>
      <div className="ml-auto flex items-center gap-1">
        <Button
          variant="ghost"
          size="icon"
          aria-label={dark ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối"}
          onClick={() => setTheme(dark ? "light" : "dark")}
        >
          {dark ? <SunIcon /> : <MoonIcon />}
        </Button>
        {me && (
          <DropdownMenu>
            <DropdownMenuTrigger render={<Button variant="ghost" className="gap-2" aria-label="Tài khoản" />}>
              <UserIcon /> <span className="hidden max-w-48 truncate sm:inline">{me.name || me.email}</span>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
              {/* A label must sit in a group: Base UI throws on opening the menu otherwise. */}
              <DropdownMenuGroup>
                <DropdownMenuLabel className="flex flex-col">
                  <span className="truncate">{me.email}</span>
                  <span className="text-xs font-normal text-muted-foreground">{ROLE[me.role]}</span>
                </DropdownMenuLabel>
              </DropdownMenuGroup>
              {me.tenants.length > 1 && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">Tổ chức</DropdownMenuLabel>
                    {me.tenants.map((t) => (
                      <DropdownMenuItem
                        key={t.id}
                        onClick={() => t.id !== me.tenant_id && switchTenant.mutate(t.id, { onSuccess: reset })}
                      >
                        <BuildingIcon /> <span className="flex-1 truncate">{t.name}</span>
                        {t.id === me.tenant_id && <CheckIcon />}
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuGroup>
                </>
              )}
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={leave}>
                <LogOutIcon /> Đăng xuất
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
        {me && (
          <Tooltip>
            <TooltipTrigger render={<Button variant="ghost" size="icon" aria-label="Đăng xuất" onClick={leave} />}>
              <LogOutIcon />
            </TooltipTrigger>
            <TooltipContent>Đăng xuất</TooltipContent>
          </Tooltip>
        )}
      </div>
    </header>
  );
}
