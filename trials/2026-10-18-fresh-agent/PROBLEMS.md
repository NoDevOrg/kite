# 39 problems to solve in kite

Write every function below in one file, `solutions.kite`, with exactly these names and parameter orders. Helper functions and types are fine. Hidden tests call each function on random inputs within the stated limits and compare the result with `==`, so follow the ordering rules exactly.

Declare these two enums at the top of your file exactly as written. The hidden tests build values with them.

```
enum Chain { link(Int, Chain), nothing }      // a linked list: link(1, link(2, nothing))
enum Tree { leaf, node(Tree, Int, Tree) }     // node(left, value, right); leaf is an empty tree
```

## Array

1. `two_sum(nums: List<Int>, target: Int) -> List<Int>`: the indices `[i, j]`, with `i < j`, of the two numbers that add up to `target`. Exactly one such pair exists. `two_sum([2, 7, 11, 15], 9) == [0, 1]`
2. `max_profit(prices: List<Int>) -> Int`: the best profit from buying on one day and selling on a later day, or 0 if no trade makes money. `prices` is non-empty. `max_profit([7, 1, 5, 3, 6, 4]) == 5`
3. `contains_duplicate(nums: List<Int>) -> Bool`: whether any value appears twice. `nums` may be empty. `contains_duplicate([1, 2, 3, 1]) == true`
4. `product_except_self(nums: List<Int>) -> List<Int>`: element `i` is the product of every element except `nums[i]`. Values may be zero or negative; `nums` has at least 2 items. `product_except_self([1, 2, 3, 4]) == [24, 12, 8, 6]`
5. `max_subarray(nums: List<Int>) -> Int`: the largest sum of a non-empty contiguous run. `nums` is non-empty. `max_subarray([-2, 1, -3, 4, -1, 2, 1, -5, 4]) == 6`
6. `search_rotated(nums: List<Int>, target: Int) -> Int`: `nums` is an ascending list of distinct values, rotated at some point. Return the index of `target`, or -1. `search_rotated([4, 5, 6, 7, 0, 1, 2], 0) == 4`
7. `max_area(heights: List<Int>) -> Int`: choose two lines `i < j`; the area is `(j - i) * min(heights[i], heights[j])`. Return the largest. At least 2 heights. `max_area([1, 8, 6, 2, 5, 4, 8, 3, 7]) == 49`
8. `three_sum(nums: List<Int>) -> List<List<Int>>`: every distinct triplet of values from different positions that sums to 0. Sort each triplet ascending, and sort the list of triplets ascending, comparing element by element. `three_sum([-1, 0, 1, 2, -1, -4]) == [[-1, -1, 2], [-1, 0, 1]]`

## Dynamic programming

9. `climb_stairs(n: Int) -> Int`: the number of ways to climb `n` steps taking 1 or 2 at a time. `n >= 1`. `climb_stairs(3) == 3`
10. `coin_change(coins: List<Int>, amount: Int) -> Int`: the fewest coins that sum to `amount`, using any coin any number of times, or -1 if impossible. Coins are distinct and positive; `amount >= 0`. `coin_change([1, 2, 5], 11) == 3`, `coin_change([2], 3) == -1`
11. `length_of_lis(nums: List<Int>) -> Int`: the length of the longest strictly increasing subsequence. `nums` is non-empty. `length_of_lis([10, 9, 2, 5, 3, 7, 101, 18]) == 4`
12. `lcs(a: String, b: String) -> Int`: the length of the longest common subsequence. Either string may be empty. `lcs("abcde", "ace") == 3`
13. `rob(nums: List<Int>) -> Int`: the largest sum of values with no two adjacent. `nums` may be empty, giving 0. `rob([2, 7, 9, 3, 1]) == 12`
14. `num_decodings(s: String) -> Int`: the number of ways to decode a digit string where "1" is A through "26" is Z. A piece can't start with "0". `s` is non-empty and may contain zeros. `num_decodings("226") == 3`, `num_decodings("06") == 0`
15. `unique_paths(m: Int, n: Int) -> Int`: the number of paths from the top-left to the bottom-right of an `m` by `n` grid, moving only right or down. `unique_paths(3, 7) == 28`
16. `can_jump(nums: List<Int>) -> Bool`: start at index 0; from index `i` you may jump up to `nums[i]` steps forward. Can you reach the last index? `nums` is non-empty. `can_jump([3, 2, 1, 0, 4]) == false`
17. `word_break(s: String, words: List<String>) -> Bool`: whether `s` splits into a sequence of words from `words`, reusing words as often as you like. `word_break("applepenapple", ["apple", "pen"]) == true`

## Graph

18. `num_islands(grid: List<List<String>>) -> Int`: cells are `"1"` for land and `"0"` for water. Count groups of land connected up, down, left or right. The grid is rectangular and at least 1 by 1. `num_islands([["1", "1", "0"], ["0", "0", "0"], ["0", "1", "1"]]) == 2`
19. `can_finish(n: Int, prereqs: List<List<Int>>) -> Bool`: courses are `0` to `n - 1`, and each pair `[course, required]` means `required` must come first. Pairs are unique and never name the same course twice. Can every course be taken? `can_finish(2, [[1, 0], [0, 1]]) == false`
20. `longest_consecutive(nums: List<Int>) -> Int`: the length of the longest run of consecutive integers among the values, in any order. `nums` may be empty or contain duplicates. `longest_consecutive([100, 4, 200, 1, 3, 2]) == 4`

## Interval

Intervals are `[start, end]` lists with `start <= end`.

21. `merge_intervals(intervals: List<List<Int>>) -> List<List<Int>>`: merge overlapping intervals, where touching ones like `[1, 4]` and `[4, 5]` count as overlapping. Return them sorted by start. Non-empty input. `merge_intervals([[1, 3], [2, 6], [8, 10], [15, 18]]) == [[1, 6], [8, 10], [15, 18]]`
22. `erase_overlap(intervals: List<List<Int>>) -> Int`: the fewest intervals to remove so the rest don't overlap. Touching intervals like `[1, 2]` and `[2, 3]` don't overlap. Input may be empty, and here `start < end`. `erase_overlap([[1, 2], [2, 3], [3, 4], [1, 3]]) == 1`

## Linked list

23. `reverse_chain(c: Chain) -> Chain`: the chain reversed. `reverse_chain(link(1, link(2, nothing))) == link(2, link(1, nothing))`
24. `merge_chains(a: Chain, b: Chain) -> Chain`: merge two ascending chains into one ascending chain. Either may be `nothing`.

## Matrix

25. `spiral(m: List<List<Int>>) -> List<Int>`: the values in clockwise spiral order from the top-left. Rectangular, at least 1 by 1. `spiral([[1, 2, 3], [4, 5, 6], [7, 8, 9]]) == [1, 2, 3, 6, 9, 8, 7, 4, 5]`
26. `rotate(m: List<List<Int>>) -> List<List<Int>>`: an n by n matrix turned 90 degrees clockwise. `rotate([[1, 2], [3, 4]]) == [[3, 1], [4, 2]]`

## String

27. `is_anagram(s: String, t: String) -> Bool`: whether `t` is a rearrangement of `s`. `is_anagram("anagram", "nagaram") == true`
28. `is_valid_parens(s: String) -> Bool`: `s` holds only `()[]{}`. True when every bracket closes in the right order. The empty string is valid. `is_valid_parens("([])") == true`, `is_valid_parens("(]") == false`
29. `is_palindrome(s: String) -> Bool`: lowercase `s`, keep only letters and digits, and check whether it reads the same backwards. `is_palindrome("A man, a plan, a canal: Panama") == true`
30. `longest_unique_substring(s: String) -> Int`: the length of the longest substring with no repeated character. `s` may be empty. `longest_unique_substring("pwwkew") == 3`
31. `group_anagrams(words: List<String>) -> List<List<String>>`: group words that are anagrams of each other. Sort each group ascending, then sort the groups ascending, comparing element by element. Keep duplicate words. `group_anagrams(["eat", "tea", "tan", "ate", "nat", "bat"]) == [["ate", "eat", "tea"], ["bat"], ["nat", "tan"]]`
32. `count_palindromes(s: String) -> Int`: the number of palindromic substrings, counting each start and end position separately. `count_palindromes("aaa") == 6`
33. `longest_palindrome(s: String) -> String`: the longest palindromic substring; on a tie, the one that starts earliest. `s` is non-empty. `longest_palindrome("babad") == "bab"`

## Tree

34. `max_depth(t: Tree) -> Int`: the number of nodes on the longest root-to-leaf path. `leaf` has depth 0.
35. `same_tree(a: Tree, b: Tree) -> Bool`: the same shape with the same values.
36. `invert(t: Tree) -> Tree`: swap the left and right children of every node.
37. `level_order(t: Tree) -> List<List<Int>>`: values level by level from the top, each level left to right. `leaf` gives `[]`. For `node(node(leaf, 9, leaf), 3, node(node(leaf, 15, leaf), 20, node(leaf, 7, leaf)))` the answer is `[[3], [9, 20], [15, 7]]`.
38. `is_valid_bst(t: Tree) -> Bool`: true when every value in each node's left subtree is less than the node's value, and every value in its right subtree is greater. Equal values make it invalid. `leaf` is valid.

## Heap

39. `top_k_frequent(nums: List<Int>, k: Int) -> List<Int>`: the `k` most frequent values, most frequent first; ties go to the smaller value. `k` is at least 1 and at most the number of distinct values. `top_k_frequent([1, 1, 1, 2, 2, 3], 2) == [1, 2]`
