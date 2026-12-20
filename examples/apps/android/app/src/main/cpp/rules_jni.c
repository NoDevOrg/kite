// Exposes the compiled checkout rule to Rules.kt. Kite has no Kotlin binding.
#include <jni.h>
#include <stdlib.h>
#include <string.h>

#include "rules.h"
#include "rules_names.h"

// A record result has one export per field, numbered in declaration order.
// FIELD(KiteSummary_items, summary) is kiter_0_summary while items comes first.
#define PASTE(index, fn) kiter_##index##_##fn
#define FIELD(index, fn) PASTE(index, fn)
#define NATIVE(type, name) JNIEXPORT type JNICALL Java_dev_kite_examples_checkout_Rules_##name

// The case names of one enum, in tag order.
NATIVE(jobjectArray, caseNames)(JNIEnv *env, jobject self, jstring enum_name) {
  (void)self;
  const char *wanted = (*env)->GetStringUTFChars(env, enum_name, NULL);
  if (!wanted) return NULL;
  const char *const *names = strcmp(wanted, "Stock") == 0  ? KiteStock_names
                             : strcmp(wanted, "Card") == 0 ? KiteCard_names
                                                           : KiteLabel_names;
  (*env)->ReleaseStringUTFChars(env, enum_name, wanted);
  jsize count = 0;
  while (names[count]) count++;
  jobjectArray result =
      (*env)->NewObjectArray(env, count, (*env)->FindClass(env, "java/lang/String"), NULL);
  for (jsize i = 0; result && i < count; i++)
    (*env)->SetObjectArrayElement(env, result, i, (*env)->NewStringUTF(env, names[i]));
  return result;
}

// Returns items, waiting and blocked, in that order. Both arrays have one entry per line.
NATIVE(jlongArray, summary)(JNIEnv *env, jobject self, jlongArray quantities, jintArray stocks) {
  (void)self;
  jsize count = (*env)->GetArrayLength(env, quantities);
  // jlong is long on 64-bit Android and the rule takes long long, so copy the values.
  long long *rows = calloc((size_t)count + 1, KiteLine_fields * sizeof *rows);
  if (!rows) return NULL;
  for (jsize i = 0; i < count; i++) {
    jlong quantity;
    jint stock;
    (*env)->GetLongArrayRegion(env, quantities, i, 1, &quantity);
    (*env)->GetIntArrayRegion(env, stocks, i, 1, &stock);
    if ((*env)->ExceptionCheck(env)) {
      free(rows);
      return NULL;
    }
    rows[i * KiteLine_fields + KiteLine_quantity] = quantity;
    rows[i * KiteLine_fields + KiteLine_stock] = stock;
  }
  jlong fields[] = {
    FIELD(KiteSummary_items, summary)(rows, count),
    FIELD(KiteSummary_waiting, summary)(rows, count),
    FIELD(KiteSummary_blocked, summary)(rows, count),
  };
  free(rows);
  jlongArray result = (*env)->NewLongArray(env, 3);
  if (result) (*env)->SetLongArrayRegion(env, result, 0, 3, fields);
  return result;
}

// Returns the label's tag and disabled, in that order. checkout_button_args lists
// the parameters below in the order the rule takes them.
NATIVE(jintArray, checkoutButton)(JNIEnv *env, jobject self, jboolean buyer_signedIn,
                                  jboolean buyer_card_absent, jint buyer_card, jlong items,
                                  jboolean blocked, jlong limit) {
  (void)self;
  jint fields[] = {
    FIELD(KiteButton_label, checkout_button)(checkout_button_args),
    FIELD(KiteButton_disabled, checkout_button)(checkout_button_args),
  };
  jintArray result = (*env)->NewIntArray(env, 2);
  if (result) (*env)->SetIntArrayRegion(env, result, 0, 2, fields);
  return result;
}
