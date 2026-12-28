import { createRootRoute, createRoute, createRouter, Outlet } from "@tanstack/react-router";
import { AppShell } from "./app/AppShell";
import { LoginPage } from "./features/auth/LoginPage";
import { MembersPage } from "./features/auth/MembersPage";
import { SignupPage } from "./features/auth/SignupPage";
import { ChatView } from "./features/chat/ChatView";
import { NewChat } from "./features/chat/NewChat";
import { TrashPage } from "./features/conversations/TrashPage";
import { DocumentPage } from "./features/documents/DocumentPage";
import { DocumentsPage } from "./features/documents/DocumentsPage";

const rootRoute = createRootRoute({ component: Outlet });
// Every page but the sign-in page shows the organisation's data, inside the app shell, which signs out
// whoever has no session.
const appRoute = createRoute({ getParentRoute: () => rootRoute, id: "app", component: AppShell });
const getParentRoute = () => appRoute;

export const router = createRouter({
  routeTree: rootRoute.addChildren([
    createRoute({ getParentRoute: () => rootRoute, path: "/login", component: LoginPage }),
    createRoute({ getParentRoute: () => rootRoute, path: "/signup", component: SignupPage }),
    appRoute.addChildren([
      createRoute({ getParentRoute, path: "/", component: NewChat }),
      createRoute({ getParentRoute, path: "/c/$conversationId", component: ChatView }),
      createRoute({ getParentRoute, path: "/documents", component: DocumentsPage }),
      createRoute({ getParentRoute, path: "/documents/$documentId", component: DocumentPage }),
      createRoute({ getParentRoute, path: "/members", component: MembersPage }),
      createRoute({ getParentRoute, path: "/trash", component: TrashPage }),
    ]),
  ]),
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
