#include "window.h"

static void activate(GtkApplication *app) {
  struct window *checkout = window_new();
  gtk_window_set_application(checkout->window, app);
  gtk_window_present(checkout->window);
}

int main(int argc, char **argv) {
  GtkApplication *app = gtk_application_new("dev.kite.examples.checkout", G_APPLICATION_NON_UNIQUE);
  g_signal_connect(app, "activate", G_CALLBACK(activate), NULL);
  int status = g_application_run(G_APPLICATION(app), argc, argv);
  g_object_unref(app);
  return status;
}
