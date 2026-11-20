import { createBrowserRouter, Outlet } from "react-router";
import { Layout } from "../components/Layout";
import { ReviewDashboardPage } from "../features/dashboard/ReviewDashboardPage";
import { GuidelinesPage } from "../features/guidelines/GuidelinesPage";
import { ReviewView } from "../features/review/ReviewView";
import { NotFoundPage } from "./NotFoundPage";

export const router = createBrowserRouter([
  {
    path: "/",
    element: (
      <Layout>
        <Outlet />
      </Layout>
    ),
    children: [
      {
        index: true,
        element: <ReviewDashboardPage />,
      },
      {
        path: "reviews/:id",
        element: <ReviewView />,
      },
      {
        path: "guidelines",
        element: <GuidelinesPage />,
      },
      {
        path: "*",
        element: <NotFoundPage />,
      },
    ],
  },
]);
