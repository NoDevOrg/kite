// Changes controls in the real window and reads the button. Needs a display.
#include "window.h"

static void expect(struct window *checkout, const char *step, const char *label, gboolean sensitive) {
  const char *got = gtk_button_get_label(checkout->button);
  gboolean got_sensitive = gtk_widget_get_sensitive(GTK_WIDGET(checkout->button));
  g_print("%s: \"%s\", %s\n", step, got, got_sensitive ? "enabled" : "disabled");
  if (g_strcmp0(got, label) != 0 || got_sensitive != sensitive)
    g_error("expected \"%s\", %s", label, sensitive ? "enabled" : "disabled");
}

int main(void) {
  gtk_init();
  struct window *checkout = window_new();
  expect(checkout, "at launch", "Place order", TRUE);
  gtk_spin_button_set_value(checkout->quantity[0], 9);
  gtk_spin_button_set_value(checkout->quantity[1], 2);
  expect(checkout, "eleven items", "Over the 10-item limit", FALSE);
  gtk_spin_button_set_value(checkout->quantity[2], 1);
  expect(checkout, "a sold-out line", "Remove sold-out items", FALSE);
  gtk_switch_set_active(checkout->signed_in, FALSE);
  expect(checkout, "signed out", "Sign in to check out", TRUE);
  g_print("4 window checks passed\n");
  return 0;
}
