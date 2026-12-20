#pragma once
#include <gtk/gtk.h>

struct window {
  GtkWindow *window;
  GtkSwitch *signed_in;
  GtkDropDown *card;
  GtkSpinButton *quantity[3];
  GtkDropDown *stock[3];
  GtkLabel *total;
  GtkButton *button;
};

// The window owns the returned struct and frees it.
struct window *window_new(void);
